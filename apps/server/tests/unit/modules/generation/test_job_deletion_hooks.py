from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.unit.modules.generation.support import Harness

from motionile.core.errors import ConflictError
from motionile.core.ids import new_id


class RefusingJobError(ConflictError):
    default_code = "job_has_active_publication"


class RecordingHook:
    def __init__(self, harness: Harness, refuse: bool = False) -> None:
        self.harness = harness
        self.refuse = refuse
        self.calls: list[tuple[str, UUID, int]] = []

    async def check(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> None:
        del session, user_id
        self.calls.append(("check", job_id, len(self.harness.renders.deleted)))
        if self.refuse:
            raise RefusingJobError

    async def cleanup(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> None:
        del session, user_id
        self.calls.append(("cleanup", job_id, len(self.harness.renders.deleted)))


async def test_the_hooks_check_and_clean_up_before_the_render_and_the_job_are_deleted(harness: Harness) -> None:
    hook = RecordingHook(harness)
    harness.deletion.register("publishing", hook)
    job = harness.world.add_job(harness.user_id, status="completed", render_id=new_id())

    await harness.service.delete(harness.session, harness.user_id, job.id)

    assert hook.calls == [("check", job.id, 0), ("cleanup", job.id, 0)]
    assert job.id not in harness.world.jobs
    assert len(harness.renders.deleted) == 1


async def test_a_refusing_hook_keeps_the_job_and_its_render(harness: Harness) -> None:
    hook = RecordingHook(harness, refuse=True)
    harness.deletion.register("publishing", hook)
    job = harness.world.add_job(harness.user_id, status="completed", render_id=new_id())

    with pytest.raises(RefusingJobError) as caught:
        await harness.service.delete(harness.session, harness.user_id, job.id)

    assert caught.value.code == "job_has_active_publication"
    assert [name for name, _, _ in hook.calls] == ["check"]
    assert job.id in harness.world.jobs
    assert harness.renders.deleted == []


async def test_a_second_hook_with_the_same_name_is_rejected(harness: Harness) -> None:
    harness.deletion.register("publishing", RecordingHook(harness))

    with pytest.raises(ValueError, match="already exists"):
        harness.deletion.register("publishing", RecordingHook(harness))
    assert harness.deletion.names() == ("publishing",)
