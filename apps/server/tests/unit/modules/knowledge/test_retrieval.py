import inspect
import re
from collections.abc import Sequence
from uuid import UUID

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql import ClauseElement
from tests.fakes.knowledge import ScriptedSearch
from tests.unit.modules.knowledge.support import OTHER, USER, build_harness

from motionile.core.ids import new_id
from motionile.engine.ai.rag import apply_rerank
from motionile.modules.knowledge import KnowledgeService
from motionile.modules.knowledge.models import EMBEDDING_DIMENSIONS
from motionile.modules.knowledge.ports import RerankCandidate, Reranker, RetrievedPassage
from motionile.modules.knowledge.retrieval import keyword_query, retrieve
from motionile.modules.knowledge.search_repository import (
    RankedChunk,
    SearchStore,
    eligible_statement,
    passages_statement,
    text_statement,
    vector_statement,
)

EMBEDDING = [0.0] * EMBEDDING_DIMENSIONS


def compiled(statement: ClauseElement) -> str:
    return str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": False}))


def passage(
    chunk_id: UUID, *, tokens: int = 100, flagged: bool = False, source_id: UUID | None = None
) -> RetrievedPassage:
    return RetrievedPassage(
        chunk_id, source_id or new_id(), "Title", "https://example.com", "Heading", "text", tokens, flagged
    )


def scripted(
    *passages: RetrievedPassage, vector: Sequence[RankedChunk] = (), text: Sequence[RankedChunk] = ()
) -> ScriptedSearch:
    return ScriptedSearch(
        eligible=[new_id()],
        vector=list(vector),
        text=list(text),
        found={item.chunk_id: item for item in passages},
    )


async def retrieve_with(
    search: ScriptedSearch,
    *,
    query: str = "How do tides work?",
    budget: int = 1_000,
    top_k: int = 8,
    rerank: Reranker | None = None,
) -> list[RetrievedPassage]:
    return await retrieve(
        search,
        user_id=USER,
        source_ids=[new_id()],
        job_id=None,
        query_text=query,
        query_embedding=EMBEDDING,
        token_budget=budget,
        top_k=top_k,
        rerank=rerank,
    )


def test_the_vector_query_filters_by_owner_and_eligible_sources_and_orders_by_cosine_distance() -> None:
    sql = compiled(vector_statement(USER, [new_id()], EMBEDDING, 24))

    assert "rag_chunks.user_id = %(user_id_1)s" in sql
    assert "rag_chunks.source_id IN" in sql
    assert "ORDER BY rag_chunks.embedding <=> %(embedding_1)s" in sql
    assert "LIMIT" in sql


def test_the_text_query_filters_by_owner_and_ranks_with_cover_density() -> None:
    sql = compiled(text_statement(USER, [new_id()], "tides moon", 24))

    assert "rag_chunks.user_id = %(user_id_1)s" in sql
    assert "rag_chunks.source_id IN" in sql
    assert "rag_chunks.content_tsv @@" in sql
    assert "plainto_tsquery('simple'" in sql
    assert "ts_rank_cd(rag_chunks.content_tsv" in sql
    assert "ORDER BY ts_rank_cd" in sql
    assert "DESC" in sql


def test_both_queries_bind_the_same_owner() -> None:
    owner = new_id()
    vector = vector_statement(owner, [new_id()], EMBEDDING, 5).compile(dialect=postgresql.dialect())
    text = text_statement(owner, [new_id()], "tides", 5).compile(dialect=postgresql.dialect())

    assert owner in vector.params.values()
    assert owner in text.params.values()


def test_source_eligibility_requires_the_owner_a_ready_status_and_attachment_or_the_job() -> None:
    job_id = new_id()
    sql = compiled(eligible_statement(USER, [new_id()], job_id))

    assert "rag_sources.user_id = %(user_id_1)s" in sql
    assert "rag_sources.status = %(status_1)s" in sql
    assert "rag_sources.job_id IS NULL" in sql
    assert "rag_sources.job_id = %(job_id_1)s" in sql
    without_job = compiled(eligible_statement(USER, [new_id()], None))
    assert "rag_sources.job_id = " not in without_job
    assert "rag_sources.job_id IS NULL" in without_job


def test_chunk_lookup_by_ids_filters_by_owner_on_both_tables() -> None:
    sql = compiled(passages_statement(USER, [new_id()]))

    assert re.search(r"rag_chunks\.user_id = %\(user_id_\d\)s", sql)
    assert re.search(r"rag_sources\.user_id = %\(user_id_\d\)s", sql)
    assert "rag_chunks.id IN" in sql


def test_there_is_no_retrieval_entry_point_without_an_owner() -> None:
    for function in (KnowledgeService.retrieve, KnowledgeService.chunks_by_ids, retrieve):
        parameter = inspect.signature(function).parameters["user_id"]
        assert parameter.default is inspect.Parameter.empty
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    for name in ("vector_ranking", "text_ranking", "passages", "eligible_source_ids"):
        assert "user_id" in inspect.signature(getattr(SearchStore, name)).parameters


def test_keywords_drop_stop_words_short_words_and_repeats() -> None:
    assert keyword_query("How does the Moon pull the tides? The tides!") == "moon pull tides"
    assert keyword_query("what is it") == ""
    assert keyword_query("") == ""
    assert len(keyword_query(" ".join(f"word{index}" for index in range(100))).split()) == 24


async def test_unknown_sources_return_nothing_and_run_no_search() -> None:
    search = ScriptedSearch()

    assert await retrieve_with(search) == []
    assert [name for name, _, _ in search.calls] == ["eligible"]


async def test_fusion_rewards_agreement_between_the_vector_and_text_rankings() -> None:
    a, b, c = new_id(), new_id(), new_id()
    search = scripted(
        passage(a),
        passage(b),
        passage(c),
        vector=[RankedChunk(a, False), RankedChunk(b, False)],
        text=[RankedChunk(c, False), RankedChunk(b, False)],
    )

    result = await retrieve_with(search)

    assert [item.chunk_id for item in result] == [b, a, c]


async def test_flagged_passages_are_ranked_below_clean_ones() -> None:
    first, second, third = new_id(), new_id(), new_id()
    search = scripted(
        passage(first, flagged=True),
        passage(second),
        passage(third),
        vector=[RankedChunk(first, True), RankedChunk(second, False), RankedChunk(third, False)],
        text=[RankedChunk(first, True)],
    )

    result = await retrieve_with(search)

    assert [item.chunk_id for item in result] == [second, third, first]
    assert result[-1].flagged


async def test_the_token_budget_and_top_k_bound_the_result() -> None:
    ids = [new_id() for _ in range(6)]
    search = scripted(*[passage(chunk_id, tokens=100) for chunk_id in ids], vector=[RankedChunk(i, False) for i in ids])

    assert len(await retrieve_with(search, budget=250)) == 2
    assert len(await retrieve_with(search, budget=10_000, top_k=3)) == 3


async def test_a_passage_larger_than_the_budget_is_skipped_for_a_smaller_one() -> None:
    big, small = new_id(), new_id()
    search = scripted(
        passage(big, tokens=900),
        passage(small, tokens=100),
        vector=[RankedChunk(big, False), RankedChunk(small, False)],
    )

    assert [item.chunk_id for item in await retrieve_with(search, budget=500)] == [small]


async def test_the_text_query_is_skipped_when_the_question_has_no_keywords() -> None:
    chunk = new_id()
    search = scripted(passage(chunk), vector=[RankedChunk(chunk, False)])

    await retrieve_with(search, query="what is it")

    assert "text" not in [name for name, _, _ in search.calls]


async def test_every_search_call_carries_the_owner() -> None:
    chunk = new_id()
    search = scripted(passage(chunk), vector=[RankedChunk(chunk, False)], text=[RankedChunk(chunk, False)])

    await retrieve_with(search)

    assert {user_id for _, user_id, _ in search.calls} == {USER}
    assert [name for name, _, _ in search.calls] == ["eligible", "vector", "text", "passages"]


async def test_rerank_reorders_candidates_but_flagged_passages_stay_last() -> None:
    a, b, c = new_id(), new_id(), new_id()
    search = scripted(
        passage(a),
        passage(b, flagged=True),
        passage(c),
        vector=[RankedChunk(a, False), RankedChunk(c, False), RankedChunk(b, True)],
    )
    seen: list[list[UUID]] = []

    async def prefer_flagged_first(query: str, candidates: Sequence[RerankCandidate]) -> Sequence[UUID]:
        assert query == "How do tides work?"
        seen.append([candidate.chunk_id for candidate in candidates])
        return [b, c, a]

    result = await retrieve_with(search, rerank=prefer_flagged_first)

    assert seen == [[a, c, b]]
    assert [item.chunk_id for item in result] == [c, a, b]


async def test_a_failing_reranker_falls_back_to_the_fused_order() -> None:
    a, b = new_id(), new_id()
    search = scripted(passage(a), passage(b), vector=[RankedChunk(a, False), RankedChunk(b, False)])

    async def broken(query: str, candidates: Sequence[RerankCandidate]) -> Sequence[UUID]:
        raise RuntimeError(query + str(len(candidates)))

    assert [item.chunk_id for item in await retrieve_with(search, rerank=broken)] == [a, b]


@pytest.mark.parametrize(("budget", "top_k"), [(0, 5), (100, 0)])
async def test_non_positive_budgets_are_rejected(budget: int, top_k: int) -> None:
    with pytest.raises(ValueError, match="positive"):
        await retrieve_with(ScriptedSearch(), budget=budget, top_k=top_k)


async def test_a_query_embedding_of_the_wrong_size_is_rejected() -> None:
    with pytest.raises(ValueError, match="dimensions"):
        await retrieve(
            ScriptedSearch(),
            user_id=USER,
            source_ids=[],
            job_id=None,
            query_text="x",
            query_embedding=[0.0],
            token_budget=10,
            top_k=1,
            rerank=None,
        )


async def test_the_service_delegates_retrieval_and_chunk_lookup_to_the_search_store() -> None:
    harness = build_harness()
    chunk = new_id()
    harness.search.eligible = [new_id()]
    harness.search.vector = [RankedChunk(chunk, False)]
    harness.search.found = {chunk: passage(chunk)}
    async with harness.world.transaction() as session:
        result = await harness.service.retrieve(
            session,
            user_id=OTHER,
            source_ids=[new_id()],
            job_id=new_id(),
            query_text="tides",
            query_embedding=EMBEDDING,
            token_budget=500,
            top_k=4,
        )
        looked_up = await harness.service.chunks_by_ids(session, user_id=OTHER, chunk_ids=[chunk])

    assert [item.chunk_id for item in result] == [chunk]
    assert set(looked_up) == {chunk}
    assert {user_id for _, user_id, _ in harness.search.calls} == {OTHER}


def test_apply_rerank_keeps_unknown_ids_out_and_unranked_items_in_order() -> None:
    items = ["a", "b", "c", "d"]

    assert apply_rerank(items, ["c", "zzz", "a", "c"], key=lambda item: item) == ["c", "a", "b", "d"]
    assert apply_rerank(items, [], key=lambda item: item) == items
    assert apply_rerank([], ["a"], key=lambda item: item) == []
