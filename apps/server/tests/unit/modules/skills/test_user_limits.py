from typing import Any
from uuid import UUID

import pytest
from tests.unit.modules.skills.user_support import CONTEXT, OTHER, USER, UserHarness, draft, make_user_harness

from motionile.modules.media import skill_version_prefix
from motionile.modules.skills.exceptions import SkillStorageLimitReachedError, SkillVersionLimitReachedError

KILOBYTE = 1024


def body_of(size: int, mark: str = "a") -> str:
    return f"# Notes\n\n{mark * size}\n"


async def saved_version(harness: UserHarness, skill_id: UUID, **changes: Any) -> int:
    detail = await harness.service.update(USER, skill_id, draft(**changes), CONTEXT)
    await harness.scan_all()
    return detail.latest_version


async def numbers(harness: UserHarness, skill_id: UUID) -> list[int]:
    return [item.version for item in (await harness.service.get(USER, skill_id)).versions]


async def test_saving_past_the_version_cap_prunes_the_oldest_version_that_is_not_in_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = make_user_harness(monkeypatch, versions=3)
    skill_id = await harness.create(draft())
    await harness.scan_all()
    for index in range(2, 5):
        await saved_version(harness, skill_id, body=body_of(10, str(index)))

    assert await numbers(harness, skill_id) == [4, 3, 2]
    detail = await harness.service.get(USER, skill_id)
    assert detail.current_version == 4
    assert len(harness.world.versions) == 3


async def test_pruning_deletes_the_stored_objects_of_the_removed_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch, versions=2)
    files = [{"path": "notes/one.md", "content": "# One\n"}]
    skill_id = await harness.create(draft(files=files))
    await harness.scan_all()
    first = next(iter(harness.world.versions))
    prefix = skill_version_prefix(USER, first)
    assert any(key.startswith(prefix) for key in harness.world.storage.objects)

    await saved_version(harness, skill_id, body=body_of(10, "b"), keep_files=["notes/one.md"])
    await saved_version(harness, skill_id, body=body_of(10, "c"), keep_files=["notes/one.md"])

    assert first not in harness.world.versions
    assert not any(key.startswith(prefix) for key in harness.world.storage.objects)
    assert await numbers(harness, skill_id) == [3, 2]


async def test_the_current_version_is_never_pruned(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch, versions=2)
    skill_id = await harness.create(draft())
    await harness.scan_all()
    await saved_version(harness, skill_id, body=body_of(10, "b"))
    await harness.service.rollback(USER, skill_id, 1, CONTEXT)

    await saved_version(harness, skill_id, body=body_of(10, "c"))

    assert await numbers(harness, skill_id) == [3, 1]


async def test_a_version_waiting_for_its_scan_is_never_pruned(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch, versions=2)
    skill_id = await harness.create(draft())
    await harness.scan_all()
    await harness.service.update(USER, skill_id, draft(body=body_of(10, "b")), CONTEXT)

    with pytest.raises(SkillVersionLimitReachedError) as refused:
        await harness.service.update(USER, skill_id, draft(body=body_of(10, "c")), CONTEXT)

    assert refused.value.code == "skill_version_limit_reached"
    assert refused.value.status_code == 409
    assert await numbers(harness, skill_id) == [2, 1]


async def test_a_version_used_by_a_job_is_never_pruned(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch, versions=2)
    skill_id = await harness.create(draft())
    await harness.scan_all()
    first = next(iter(harness.world.versions))
    harness.world.versions_used_by_jobs.add(first)
    await saved_version(harness, skill_id, body=body_of(10, "b"))

    with pytest.raises(SkillVersionLimitReachedError):
        await harness.service.update(USER, skill_id, draft(body=body_of(10, "c")), CONTEXT)

    assert first in harness.world.versions
    assert await numbers(harness, skill_id) == [2, 1]


async def test_version_numbers_keep_counting_after_pruning(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch, versions=2)
    skill_id = await harness.create(draft())
    await harness.scan_all()
    for index in range(2, 6):
        assert await saved_version(harness, skill_id, body=body_of(10, str(index))) == index

    assert await numbers(harness, skill_id) == [5, 4]


async def test_a_new_skill_over_the_storage_cap_is_refused_with_a_stable_code(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch, storage=5 * KILOBYTE)
    await harness.create(draft("first-skill", body=body_of(3 * KILOBYTE)))

    with pytest.raises(SkillStorageLimitReachedError) as refused:
        await harness.service.create(USER, draft("second-skill", body=body_of(3 * KILOBYTE)), CONTEXT)

    assert refused.value.code == "skill_storage_limit_reached"
    assert refused.value.status_code == 409
    assert len(harness.world.skills) == 1


async def test_files_count_toward_the_storage_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch, storage=5 * KILOBYTE)
    big_file = [{"path": "notes/big.md", "content": "x" * (4 * KILOBYTE)}]
    await harness.create(draft("first-skill", files=big_file))

    with pytest.raises(SkillStorageLimitReachedError):
        await harness.service.create(USER, draft("second-skill", body=body_of(2 * KILOBYTE)), CONTEXT)


async def test_a_new_version_over_the_storage_cap_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch, storage=5 * KILOBYTE)
    skill_id = await harness.create(draft(body=body_of(2 * KILOBYTE)))
    await harness.scan_all()
    await saved_version(harness, skill_id, body=body_of(2 * KILOBYTE, "b"))

    with pytest.raises(SkillStorageLimitReachedError):
        await harness.service.update(USER, skill_id, draft(body=body_of(2 * KILOBYTE, "c")), CONTEXT)

    assert await numbers(harness, skill_id) == [2, 1]


async def test_pruning_frees_storage_before_the_cap_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch, versions=2, storage=5 * KILOBYTE)
    skill_id = await harness.create(draft(body=body_of(2 * KILOBYTE)))
    await harness.scan_all()
    await saved_version(harness, skill_id, body=body_of(2 * KILOBYTE, "b"))

    await saved_version(harness, skill_id, body=body_of(2 * KILOBYTE, "c"))

    assert await numbers(harness, skill_id) == [3, 2]


async def test_the_storage_cap_is_per_user(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch, storage=5 * KILOBYTE)
    await harness.create(draft("first-skill", body=body_of(3 * KILOBYTE)))

    other = await harness.service.create(OTHER, draft("other-skill", body=body_of(3 * KILOBYTE)), CONTEXT)

    assert other.slug == "other-skill"


async def test_deleted_skills_still_count_until_they_are_purged(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch, storage=5 * KILOBYTE)
    first = await harness.create(draft("first-skill", body=body_of(3 * KILOBYTE)))
    await harness.service.delete(USER, first, CONTEXT)

    with pytest.raises(SkillStorageLimitReachedError):
        await harness.service.create(USER, draft("second-skill", body=body_of(3 * KILOBYTE)), CONTEXT)
