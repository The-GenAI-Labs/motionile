from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from tests.integration.memory.support import MemoryApi
from tests.integration.test_auth import csrf

from motionile.modules.memory import memories_enabled
from motionile.modules.memory.ai_wiring import embedder_for
from motionile.modules.memory.factory import build_memory_service
from motionile.modules.memory.repository import SqlMemoryRepository
from motionile.modules.memory.service import MemoryService


def ignore_embed(session: AsyncSession, user_id: UUID, memory_id: UUID) -> None:
    del session, user_id, memory_id


def ignore_feedback(session: AsyncSession, job_id: UUID) -> None:
    del session, job_id


def service_for(memory_api: MemoryApi) -> MemoryService:
    return build_memory_service(memory_api.media.resources, ignore_embed, ignore_feedback)


async def recall(
    memory_api: MemoryApi, user_id: UUID, query: str, *, token_budget: int | None = None, limit: int | None = None
) -> list[str]:
    async with memory_api.database.transaction() as session:
        recalled = await service_for(memory_api).recall(session, user_id, query, token_budget=token_budget, limit=limit)
    return [item.content for item in recalled.items]


async def test_the_best_match_is_recalled_first(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    await memory_api.seed(user_id, "Teaches grade nine chemistry")
    await memory_api.seed(user_id, "Prefers a calm narration tone")

    ranked = await recall(memory_api, user_id, "chemistry grade nine teaching")

    assert ranked[0] == "Teaches grade nine chemistry"
    assert set(ranked) == {"Teaches grade nine chemistry", "Prefers a calm narration tone"}


async def test_only_active_memories_are_recalled(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    await memory_api.seed(user_id, "Active note about tides")
    await memory_api.seed(user_id, "Proposed note about tides", status="proposed", source="job")
    await memory_api.seed(user_id, "Rejected note about tides", status="rejected", source="job")

    assert await recall(memory_api, user_id, "tides") == ["Active note about tides"]


async def test_one_users_memories_are_never_recalled_for_another(memory_api: MemoryApi) -> None:
    primary_id = memory_api.media.primary_id
    other_id = memory_api.media.other_id
    await memory_api.seed(other_id, "CANARY-OTHER prefers pirate narration about tides")
    await memory_api.seed(other_id, "Recent CANARY-OTHER note without any vector", embedded=False)
    await memory_api.seed(primary_id, "Teaches grade nine chemistry")

    for_primary = await recall(memory_api, primary_id, "CANARY-OTHER tides pirate narration")
    for_other = await recall(memory_api, other_id, "chemistry grade nine")

    assert for_primary == ["Teaches grade nine chemistry"]
    assert all("CANARY-OTHER" in text for text in for_other)
    assert "Teaches grade nine chemistry" not in for_other


async def test_a_filtered_index_scan_still_finds_the_owner_rows_among_many_closer_foreign_rows(
    memory_api: MemoryApi,
) -> None:
    primary_id = memory_api.media.primary_id
    other_id = memory_api.media.other_id
    query = "zebra crossing safety"
    for index in range(60):
        await memory_api.seed(other_id, f"zebra crossing safety foreign {index}", vector=memory_api.vector(query))
    await memory_api.seed(primary_id, "Owner note about volcano eruptions")
    await memory_api.seed(primary_id, "Owner note about glacier melting")
    vector = memory_api.vector(query)

    async with memory_api.database.transaction() as session:
        neighbours = await SqlMemoryRepository(session).nearest(primary_id, vector, memory_api.model, ("active",), 5)

    assert {neighbour.content for neighbour in neighbours} == {
        "Owner note about volcano eruptions",
        "Owner note about glacier melting",
    }


async def test_similarity_search_is_ordered_by_cosine_similarity(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    await memory_api.seed(user_id, "volcano eruption lava flow")
    await memory_api.seed(user_id, "volcano eruption ash cloud flow")
    await memory_api.seed(user_id, "gardening tomatoes in spring")

    async with memory_api.database.transaction() as session:
        neighbours = await SqlMemoryRepository(session).nearest(
            user_id, memory_api.vector("volcano eruption lava flow"), memory_api.model, ("active",), 3
        )

    assert [neighbour.content for neighbour in neighbours] == [
        "volcano eruption lava flow",
        "volcano eruption ash cloud flow",
        "gardening tomatoes in spring",
    ]
    assert neighbours[0].similarity > 0.99
    assert neighbours[0].similarity > neighbours[1].similarity > neighbours[2].similarity


async def test_memories_embedded_by_another_model_are_not_compared(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    await memory_api.seed(user_id, "Embedded by the current model about tides")
    await memory_api.execute("UPDATE memories SET model = 'retired-model' WHERE user_id = :id", id=user_id)

    async with memory_api.database.transaction() as session:
        neighbours = await SqlMemoryRepository(session).nearest(
            user_id, memory_api.vector("tides"), embedder_for(memory_api.media.resources).model, ("active",), 5
        )

    assert neighbours == []
    assert await recall(memory_api, user_id, "tides") == ["Embedded by the current model about tides"]


async def test_nothing_is_recalled_when_memory_is_switched_off(memory_api: MemoryApi) -> None:
    primary = memory_api.media.primary
    user_id = memory_api.media.primary_id
    await memory_api.seed(user_id, "Prefers short videos")
    current = (await primary.get("/v1/users/me/preferences")).json()

    await primary.put("/v1/users/me/preferences", json={**current, "memoryEnabled": False}, headers=csrf(primary))

    async with memory_api.database.transaction() as session:
        enabled = await memories_enabled(session, user_id)
    assert enabled is False
    assert await recall(memory_api, user_id, "short videos") == []


async def test_a_user_without_a_preferences_row_has_memory_on(memory_api: MemoryApi) -> None:
    async with memory_api.database.transaction() as session:
        assert await memories_enabled(session, memory_api.media.primary_id)


async def test_recall_marks_use_without_changing_the_edit_time(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    other_id = memory_api.media.other_id
    used = await memory_api.seed(user_id, "Prefers short videos about tides")
    untouched = await memory_api.seed(other_id, "Prefers short videos about tides")

    await recall(memory_api, user_id, "short videos tides")

    row = await memory_api.rows(
        "SELECT last_used_at IS NOT NULL, updated_at = :updated FROM memories WHERE id = :id",
        id=used.id,
        updated=used.updated_at,
    )
    assert row == [(True, True)]
    assert await memory_api.scalar("SELECT last_used_at FROM memories WHERE id = :id", id=untouched.id) is None


async def test_recall_respects_the_token_budget_and_the_limit(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    for index in range(10):
        await memory_api.seed(user_id, f"Memory number {index} about the tides and the moon")

    limited = await recall(memory_api, user_id, "tides", limit=3)
    tiny = await recall(memory_api, user_id, "tides", token_budget=1)

    assert len(limited) == 3
    assert tiny == []


async def test_recall_runs_on_the_callers_session(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    await memory_api.seed(user_id, "Prefers short videos about tides")
    async with memory_api.database.transaction() as session:
        recalled = await service_for(memory_api).recall(session, user_id, "tides")
        inside = await session.scalar(text("SELECT count(*) FROM memories WHERE last_used_at IS NOT NULL"))

    assert recalled.ids
    assert inside == 1


async def by_ids(memory_api: MemoryApi, user_id: UUID, ids: list[UUID]) -> list[str]:
    async with memory_api.database.transaction() as session:
        recalled = await service_for(memory_api).recall_by_ids(session, user_id, ids)
    return [item.content for item in recalled.items]


async def test_lookup_by_ids_returns_active_memories_in_the_given_order(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    first = await memory_api.seed(user_id, "First note about tides")
    second = await memory_api.seed(user_id, "Second note about tides")
    proposed = await memory_api.seed(user_id, "Proposed note about tides", status="proposed", source="job")

    found = await by_ids(memory_api, user_id, [second.id, proposed.id, first.id])

    assert found == ["Second note about tides", "First note about tides"]


async def test_lookup_by_ids_drops_a_memory_that_was_deleted_since(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    kept = await memory_api.seed(user_id, "Kept note about tides")
    gone = await memory_api.seed(user_id, "Doomed note about tides")
    await memory_api.execute("DELETE FROM memories WHERE id = :id", id=gone.id)

    assert await by_ids(memory_api, user_id, [gone.id, kept.id]) == ["Kept note about tides"]


async def test_lookup_by_ids_never_returns_another_users_memory(memory_api: MemoryApi) -> None:
    primary_id = memory_api.media.primary_id
    other_id = memory_api.media.other_id
    foreign = await memory_api.seed(other_id, "CANARY-OTHER prefers pirate narration")
    own = await memory_api.seed(primary_id, "Teaches grade nine chemistry")

    assert await by_ids(memory_api, primary_id, [foreign.id, own.id]) == ["Teaches grade nine chemistry"]
    assert await by_ids(memory_api, primary_id, [foreign.id]) == []


async def test_lookup_by_ids_does_not_mark_the_memory_as_used(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    memory = await memory_api.seed(user_id, "Prefers short videos about tides")

    assert await by_ids(memory_api, user_id, [memory.id]) == ["Prefers short videos about tides"]

    assert await memory_api.scalar("SELECT last_used_at FROM memories WHERE id = :id", id=memory.id) is None
