from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.memory import DEFAULT_LIMITS
from tests.unit.modules.memory.support import OTHER, USER, Harness, build_harness

from motionile.engine.ai.llm.models import CallContext, LlmUnavailableError


async def recall(  # noqa: PLR0913
    harness: Harness,
    query: str | list[float],
    user_id: UUID = USER,
    *,
    topic: str | None = None,
    token_budget: int | None = None,
    limit: int | None = None,
) -> list[str]:
    recalled = await harness.service.recall(
        AsyncSession(), user_id, query, topic=topic, token_budget=token_budget, limit=limit
    )
    return [item.content for item in recalled.items]


async def test_the_most_relevant_memory_is_recalled_first() -> None:
    harness = build_harness()
    await harness.embedded(USER, "Teaches grade nine chemistry")
    await harness.embedded(USER, "Prefers a calm narration tone")

    ranked = await recall(harness, "chemistry grade nine teaching")

    assert ranked[0] == "Teaches grade nine chemistry"
    assert set(ranked) == {"Teaches grade nine chemistry", "Prefers a calm narration tone"}


async def test_only_active_memories_are_recalled() -> None:
    harness = build_harness()
    await harness.embedded(USER, "Active one about tides")
    await harness.embedded(USER, "Proposed one about tides", status="proposed", source="job")
    await harness.embedded(USER, "Rejected one about tides", status="rejected", source="job")

    assert await recall(harness, "tides") == ["Active one about tides"]


async def test_another_users_memories_are_never_recalled() -> None:
    harness = build_harness()
    await harness.embedded(OTHER, "Secret canary of the other user about tides")
    harness.world.add(OTHER, "Recent secret of the other user")

    assert await recall(harness, "tides canary secret") == []
    assert await recall(harness, [0.1] * 256) == []


async def test_nothing_is_recalled_when_the_user_switched_memory_off() -> None:
    harness = build_harness()
    await harness.embedded(USER, "Prefers short videos")
    harness.world.disabled.add(USER)
    recorded = len(harness.ledger.records)

    assert await recall(harness, "short videos") == []
    assert harness.world.memories[next(iter(harness.world.memories))].last_used_at is None
    assert len(harness.ledger.records) == recorded


async def test_the_token_budget_and_limit_are_capped_by_the_runtime_settings() -> None:
    harness = build_harness(limits=replace(DEFAULT_LIMITS, recall_limit=2))
    for index in range(5):
        await harness.embedded(USER, f"Memory number {index} about tides")

    assert len(await recall(harness, "tides", limit=10)) == 2
    assert len(await recall(harness, "tides", limit=1)) == 1
    assert await recall(harness, "tides", token_budget=0) == []


async def test_a_small_token_budget_keeps_the_total_within_it() -> None:
    harness = build_harness()
    for index in range(6):
        await harness.embedded(USER, f"Memory number {index} about the tides and the moon")

    recalled = await harness.service.recall(AsyncSession(), USER, "tides", token_budget=40)

    assert 0 < len(recalled.items) < 6
    assert recalled.total_tokens <= 40


async def test_recalled_memories_get_their_last_used_time_updated() -> None:
    harness = build_harness()
    used = await harness.embedded(USER, "Prefers short videos about tides")
    other = await harness.embedded(OTHER, "Prefers short videos about tides")

    await recall(harness, "short videos tides")

    assert harness.world.memories[used].last_used_at == harness.clock.now()
    assert harness.world.memories[other].last_used_at is None


async def test_memories_without_an_embedding_are_recalled_by_recency() -> None:
    harness = build_harness()
    harness.world.add(USER, "Older memory")
    harness.world.add(USER, "Newer memory")

    assert await recall(harness, "anything at all") == ["Newer memory", "Older memory"]


async def test_the_provider_being_down_falls_back_to_recency() -> None:
    class FailingEmbedder:
        model = "fake-embedding"
        dimensions = 256

        async def embed(self, texts: Sequence[str], context: CallContext) -> list[list[float]]:
            del texts, context
            raise LlmUnavailableError

    harness = build_harness(embedder=FailingEmbedder())
    harness.world.add(USER, "Older memory")
    harness.world.add(USER, "Newer memory")

    assert await recall(harness, "tides") == ["Newer memory", "Older memory"]


async def test_a_precomputed_query_vector_is_used_without_calling_the_embedder() -> None:
    harness = build_harness()
    await harness.embedded(USER, "Teaches grade nine chemistry")
    await harness.embedded(USER, "Prefers a calm narration tone")
    vector = await harness.vector_of("Prefers a calm narration tone")
    recorded = len(harness.ledger.records)

    ranked = await recall(harness, vector)

    assert ranked[0] == "Prefers a calm narration tone"
    assert len(harness.ledger.records) == recorded


async def test_the_topic_is_part_of_the_embedded_query() -> None:
    harness = build_harness()
    await harness.embedded(USER, "Teaches grade nine chemistry")
    await harness.embedded(USER, "Prefers a calm narration tone")

    ranked = await recall(harness, "", topic="chemistry teaching grade nine")

    assert ranked[0] == "Teaches grade nine chemistry"


async def test_an_empty_query_with_no_topic_does_not_embed() -> None:
    harness = build_harness()
    harness.world.add(USER, "Some memory")

    assert await recall(harness, "   ") == ["Some memory"]
    assert harness.ledger.records == []


async def test_memories_embedded_with_another_model_are_matched_by_recency_only() -> None:
    harness = build_harness()
    memory = harness.world.add(USER, "Teaches grade nine chemistry", embedding=[0.5] * 256, model="old-model")

    assert await recall(harness, "chemistry") == ["Teaches grade nine chemistry"]
    assert harness.world.memories[memory.id].last_used_at is not None


async def by_ids(
    harness: Harness, ids: Sequence[UUID], user_id: UUID = USER, *, token_budget: int | None = None
) -> list[str]:
    recalled = await harness.service.recall_by_ids(AsyncSession(), user_id, ids, token_budget=token_budget)
    return [item.content for item in recalled.items]


async def test_lookup_by_ids_returns_the_active_memories_in_the_given_order() -> None:
    harness = build_harness()
    first = await harness.embedded(USER, "First memory")
    second = await harness.embedded(USER, "Second memory")
    third = await harness.embedded(USER, "Third memory")

    assert await by_ids(harness, [third, first, second]) == ["Third memory", "First memory", "Second memory"]


async def test_lookup_by_ids_drops_deleted_proposed_and_rejected_memories() -> None:
    harness = build_harness()
    kept = await harness.embedded(USER, "Kept memory")
    deleted = await harness.embedded(USER, "Deleted memory")
    proposed = await harness.embedded(USER, "Proposed memory", status="proposed", source="job")
    rejected = await harness.embedded(USER, "Rejected memory", status="rejected", source="job")
    del harness.world.memories[deleted]

    assert await by_ids(harness, [deleted, proposed, kept, rejected]) == ["Kept memory"]


async def test_lookup_by_ids_never_returns_another_users_memory() -> None:
    harness = build_harness()
    foreign = await harness.embedded(OTHER, "Secret canary of the other user")
    own = await harness.embedded(USER, "Own memory")

    assert await by_ids(harness, [foreign, own]) == ["Own memory"]
    assert await by_ids(harness, [foreign], OTHER) == ["Secret canary of the other user"]


async def test_lookup_by_ids_shows_the_current_content_of_an_edited_memory() -> None:
    harness = build_harness()
    memory_id = await harness.embedded(USER, "Before the edit")
    harness.world.memories[memory_id].content = "After the edit"

    assert await by_ids(harness, [memory_id]) == ["After the edit"]


async def test_lookup_by_ids_does_not_touch_the_last_used_time() -> None:
    harness = build_harness()
    memory_id = await harness.embedded(USER, "Prefers short videos")
    recorded = len(harness.ledger.records)

    await by_ids(harness, [memory_id])

    assert harness.world.memories[memory_id].last_used_at is None
    assert len(harness.ledger.records) == recorded


async def test_lookup_by_ids_returns_nothing_when_the_user_switched_memory_off() -> None:
    harness = build_harness()
    memory_id = await harness.embedded(USER, "Prefers short videos")
    harness.world.disabled.add(USER)

    assert await by_ids(harness, [memory_id]) == []


async def test_lookup_by_ids_keeps_within_the_token_budget_and_the_runtime_limit() -> None:
    harness = build_harness(limits=replace(DEFAULT_LIMITS, recall_limit=2))
    ids = [await harness.embedded(USER, f"Memory number {index} about tides") for index in range(4)]

    assert len(await by_ids(harness, ids)) == 2
    assert await by_ids(harness, ids, token_budget=0) == []
    assert await by_ids(harness, []) == []


async def test_lookup_by_ids_counts_a_repeated_id_once() -> None:
    harness = build_harness()
    memory_id = await harness.embedded(USER, "Only once")

    assert await by_ids(harness, [memory_id, memory_id]) == ["Only once"]
