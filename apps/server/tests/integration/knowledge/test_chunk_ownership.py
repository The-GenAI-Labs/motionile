from uuid import UUID

import pytest
from sqlalchemy.exc import IntegrityError
from tests.integration.knowledge.fixture_server import FixtureSite
from tests.integration.knowledge.support import KnowledgeApi
from tests.unit.engine.ai.rag.documents import LONG_PARAGRAPH, html_page

from motionile.modules.knowledge.repository import NewChunk, SqlKnowledgeRepository

PAGE = html_page(f"<main><h1>Tides</h1><p>{LONG_PARAGRAPH}</p><p>{LONG_PARAGRAPH} Again.</p></main>", title="Tides")


def new_chunk(position: int, dimensions: int) -> NewChunk:
    return NewChunk(
        position=position,
        heading=None,
        content=f"Chunk number {position}",
        token_count=5,
        flagged=False,
        embedding=[0.1] * dimensions,
    )


async def test_replacing_chunks_with_another_owner_deletes_nothing(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    source = await knowledge_api.ingest_url(fixture_site.serve("/tides", PAGE))
    before = await knowledge_api.scalar("SELECT count(*) FROM rag_chunks")
    assert before > 0

    async with knowledge_api.database.transaction() as session:
        await SqlKnowledgeRepository(session).replace_chunks(UUID(source["id"]), knowledge_api.other_id, [], "model")

    assert await knowledge_api.scalar("SELECT count(*) FROM rag_chunks") == before


async def test_the_database_refuses_chunks_that_name_a_different_owner_than_their_source(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    source = await knowledge_api.ingest_url(fixture_site.serve("/tides", PAGE))
    dimensions = knowledge_api.resources.settings.ai.embedding_dimensions

    with pytest.raises(IntegrityError, match="fk_rag_chunks_source_id_user_id_rag_sources"):
        async with knowledge_api.database.transaction() as session:
            await SqlKnowledgeRepository(session).replace_chunks(
                UUID(source["id"]), knowledge_api.other_id, [new_chunk(1_000, dimensions)], "model"
            )

    assert (
        await knowledge_api.scalar("SELECT count(*) FROM rag_chunks WHERE user_id = :id", id=knowledge_api.other_id)
        == 0
    )
