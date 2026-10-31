from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.unit.modules.memory.support import JOB, OTHER, USER, build_harness

from motionile.core.resources import Resources
from motionile.engine.ai.memory import UserText
from motionile.modules.memory import hooks
from motionile.modules.memory.hooks import HOOK_NAME, export_user_memories, purge_user_memories
from motionile.modules.memory.sources import JobUserTexts, UserTextSources
from motionile.modules.users import export_registry, purge_registry


def test_the_hooks_are_registered_with_the_users_registries_when_the_package_loads() -> None:
    assert HOOK_NAME in purge_registry.names()
    with pytest.raises(ValueError, match="already exists"):
        export_registry.register(HOOK_NAME, export_user_memories)


async def test_export_covers_every_status_of_the_user_and_never_the_vector(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = build_harness()
    monkeypatch.setattr(hooks, "SqlMemoryRepository", harness.world.store)
    await harness.embedded(USER, "Active one.")
    harness.world.add(USER, "Proposed one.", status="proposed", source="job", source_ref=str(JOB))
    harness.world.add(USER, "Rejected one.", status="rejected", source="feedback", source_ref=str(JOB))
    harness.world.add(OTHER, "Not yours.")

    records = cast("list[dict[str, Any]]", await export_user_memories(AsyncSession(), USER))

    assert [(record["content"], record["status"]) for record in records] == [
        ("Active one.", "active"),
        ("Proposed one.", "proposed"),
        ("Rejected one.", "rejected"),
    ]
    assert all("embedding" not in record and "model" not in record for record in records)
    assert records[1]["source_ref"] == str(JOB)


async def test_purge_deletes_every_memory_of_the_user_and_only_theirs(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = build_harness()
    monkeypatch.setattr(hooks, "SqlMemoryRepository", harness.world.store)
    harness.world.add(USER, "Active one.")
    harness.world.add(USER, "Proposed one.", status="proposed", source="job")
    harness.world.add(USER, "Rejected one.", status="rejected", source="job")
    kept = harness.world.add(OTHER, "Not yours.")

    await purge_user_memories(cast("Resources", None), AsyncSession(), USER)

    assert list(harness.world.memories) == [kept.id]


async def test_the_loader_registry_returns_the_first_known_job_and_rejects_duplicate_names() -> None:
    sources = UserTextSources()
    known = uuid4()

    async def first(session: AsyncSession, job_id: UUID) -> JobUserTexts | None:
        del session
        return JobUserTexts(USER, [UserText("query", "q")]) if job_id == known else None

    async def second(session: AsyncSession, job_id: UUID) -> JobUserTexts | None:
        del session, job_id
        return JobUserTexts(OTHER, [])

    sources.register("one", first)
    sources.register("two", second)

    loaded = await sources.load(AsyncSession(), known)
    fallback = await sources.load(AsyncSession(), uuid4())

    assert loaded is not None
    assert loaded.user_id == USER
    assert fallback is not None
    assert fallback.user_id == OTHER
    assert sources.names() == ("one", "two")
    with pytest.raises(ValueError, match="already exists"):
        sources.register("one", first)


async def test_with_no_loader_a_job_is_unknown() -> None:
    assert await UserTextSources().load(AsyncSession(), uuid4()) is None


async def test_feedback_requests_are_deferred_once_per_job_and_only_for_real_comments() -> None:
    harness = build_harness()
    session = AsyncSession()

    short = await harness.service.propose_from_feedback(session, USER, JOB, "ok")
    first = await harness.service.propose_from_feedback(session, USER, JOB, "Loved the slower pace of this one")
    harness.world.add(USER, "Values a steady pace.", status="proposed", source="feedback", source_ref=str(JOB))
    again = await harness.service.propose_from_feedback(session, USER, JOB, "Loved the slower pace of this one")

    assert (short, first, again) == (False, True, False)


async def test_feedback_requests_are_ignored_when_memory_is_off() -> None:
    harness = build_harness()
    harness.world.disabled.add(USER)

    assert not await harness.service.propose_from_feedback(
        AsyncSession(), USER, JOB, "Loved the slower pace of this one"
    )
