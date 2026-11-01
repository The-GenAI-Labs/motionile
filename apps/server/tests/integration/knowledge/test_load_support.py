from uuid import UUID

from tests.integration.knowledge.support import KnowledgeApi

from motionile.engine.ai.llm.embeddings import hashed_vector
from motionile.entrypoints.test_support_knowledge import seed_corpus
from motionile.modules.knowledge import EMBEDDING_DIMENSIONS, knowledge_service_for

QUERY = "planets and rivers"


async def seed(api: KnowledgeApi, user_id: UUID, sources: int, chunks: int) -> list[UUID]:
    async with api.database.transaction() as session:
        return await seed_corpus(session, api.resources, user_id, sources, chunks)


async def retrieved_chunk_users(api: KnowledgeApi, user_id: UUID, source_ids: list[UUID]) -> list[UUID]:
    service = knowledge_service_for(api.resources)
    async with api.database.transaction() as session:
        passages = await service.retrieve(
            session,
            user_id=user_id,
            source_ids=source_ids,
            job_id=None,
            query_text=QUERY,
            query_embedding=hashed_vector(QUERY, EMBEDDING_DIMENSIONS),
            token_budget=5_000,
            top_k=8,
        )
    return [passage.source_id for passage in passages]


async def test_seeding_inserts_ready_sources_with_the_requested_number_of_embedded_chunks(
    knowledge_api: KnowledgeApi,
) -> None:
    source_ids = await seed(knowledge_api, knowledge_api.primary_id, 2, 40)

    assert len(source_ids) == 2
    assert (
        await knowledge_api.scalar("SELECT count(*) FROM rag_chunks WHERE user_id = :id", id=knowledge_api.primary_id)
        == 80
    )
    assert await knowledge_api.scalar("SELECT count(*) FROM rag_sources WHERE status = 'ready'") == 2
    assert await knowledge_api.scalar("SELECT count(*) FROM rag_chunks WHERE embedding IS NULL") == 0
    assert await knowledge_api.scalar("SELECT min(vector_dims(embedding)) FROM rag_chunks") == EMBEDDING_DIMENSIONS


async def test_seeded_chunks_are_found_by_the_retrieval_query_of_their_owner(knowledge_api: KnowledgeApi) -> None:
    source_ids = await seed(knowledge_api, knowledge_api.primary_id, 2, 40)

    found = await retrieved_chunk_users(knowledge_api, knowledge_api.primary_id, source_ids)

    assert found
    assert set(found) <= set(source_ids)


async def test_retrieval_never_returns_the_seeded_chunks_of_another_user(knowledge_api: KnowledgeApi) -> None:
    owned = await seed(knowledge_api, knowledge_api.primary_id, 1, 40)
    foreign = await seed(knowledge_api, knowledge_api.other_id, 1, 40)

    found = await retrieved_chunk_users(knowledge_api, knowledge_api.primary_id, [*owned, *foreign])

    assert found
    assert set(found) <= set(owned)
    assert await retrieved_chunk_users(knowledge_api, knowledge_api.primary_id, foreign) == []


async def test_seeding_is_repeatable_for_the_same_user_without_clashing(knowledge_api: KnowledgeApi) -> None:
    first = await seed(knowledge_api, knowledge_api.primary_id, 1, 10)
    second = await seed(knowledge_api, knowledge_api.primary_id, 1, 10)

    assert set(first).isdisjoint(second)
    assert await knowledge_api.scalar("SELECT count(*) FROM rag_chunks") == 20
