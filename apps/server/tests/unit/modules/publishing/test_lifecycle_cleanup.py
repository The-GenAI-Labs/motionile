from datetime import timedelta

import pytest
from tests.fakes.publications import PublicationRig
from tests.fakes.publishing import USER
from tests.unit.modules.publishing.engine_support import create, funded_rig, started

from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.exceptions import JobHasActivePublicationError
from motionile.modules.publishing.job_hooks import PublishingJobDeletion
from motionile.modules.publishing.ports import PublishableJob
from motionile.modules.publishing.publication_schemas import PublicationView
from motionile.modules.publishing.user_deletion import DeletedUserCleanup


async def scheduled(rig: PublicationRig, price: int = 4) -> tuple[PublishableJob, PublicationView]:
    rig.runtime.credits[Platform.YOUTUBE] = price
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="16:9", scheduled_at=rig.clock.now() + timedelta(hours=2))
    await rig.flow.publish(USER, view.id)
    return job, view


async def test_deleting_the_account_cancels_scheduled_and_draft_publications_and_releases_credits() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    _, held = await scheduled(rig)
    job = rig.add_job()
    draft = await create(rig, job, [rig.add_account(Platform.YOUTUBE)], aspect="16:9")
    assert await rig.wallet() == (1_000, 4)
    rig.world.deleted_users.add(USER)

    stopped = await DeletedUserCleanup(rig.deps, rig.flow).run(USER)

    assert stopped == 2
    assert rig.publication(held.id).status == "cancelled"
    assert rig.publication(draft.id).status == "cancelled"
    assert await rig.wallet() == (1_000, 0)


async def test_deleting_the_account_cancels_the_pending_targets_of_a_running_publication() -> None:
    rig, view = await started((Platform.YOUTUBE, Platform.DEVTO), prices={Platform.YOUTUBE: 3, Platform.DEVTO: 2})
    rig.world.deleted_users.add(USER)

    stopped = await DeletedUserCleanup(rig.deps, rig.flow).run(USER)

    assert stopped == 1
    assert {target.status for target in rig.world.targets.values()} == {"cancelled"}
    assert rig.publication(view.id).status == "failed"
    assert await rig.wallet() == (1_000, 0)


async def test_the_dispatcher_skips_deleted_users_and_a_late_start_cancels_the_publication() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    _, view = await scheduled(rig)
    rig.world.deleted_users.add(USER)
    rig.clock.advance(timedelta(hours=3))

    report = await rig.dispatcher.run_once()
    started_now = await rig.flow.start_scheduled(USER, view.id)

    assert report.started == 0
    assert started_now is False
    assert rig.publication(view.id).status == "cancelled"
    assert await rig.wallet() == (1_000, 0)


async def test_the_runner_stops_a_target_of_a_deleted_user_without_calling_the_platform() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    rig.world.deleted_users.add(USER)

    await rig.pump()

    target = rig.target(target_id)
    assert (target.status, target.last_error_code, target.credits_reserved) == ("cancelled", "user_deleted", 0)
    assert rig.script.calls == []
    assert await rig.wallet() == (1_000, 0)


async def test_a_video_cannot_be_deleted_while_a_publication_is_scheduled_or_running() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    job, view = await scheduled(rig)
    hook = PublishingJobDeletion(rig.world.publication_store, lambda: rig.deps.credits)

    with pytest.raises(JobHasActivePublicationError):
        await hook_check(hook, rig, job)
    await rig.flow.cancel(USER, view.id)

    await hook_check(hook, rig, job)


async def hook_check(hook: PublishingJobDeletion, rig: PublicationRig, job: PublishableJob) -> None:
    async with rig.world.transaction() as session:
        await hook.check(session, USER, job.id)


async def test_deleting_a_video_releases_reservations_and_removes_its_publications() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    hook = PublishingJobDeletion(rig.world.publication_store, lambda: rig.deps.credits)
    rig.publication(view.id).status = "failed"
    assert await rig.wallet() == (1_000, 3)

    async with rig.world.transaction() as session:
        await hook.cleanup(session, USER, view.job_id)

    assert await rig.wallet() == (1_000, 0)
    assert rig.world.publications == {}
    assert target_id not in rig.world.targets
