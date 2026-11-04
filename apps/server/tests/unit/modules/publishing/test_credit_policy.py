from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.publications import InMemoryAdminStore, PublicationRig
from tests.fakes.publishing import USER
from tests.unit.modules.publishing.engine_support import create, funded_rig, started

from motionile.core.ids import new_id
from motionile.modules.credits import ReserveCommand
from motionile.modules.media import Aspect
from motionile.modules.publishing.admin_service import AdminPublishingService
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.providers import ProviderCallError, Stage
from motionile.modules.publishing.publication_schemas import PublicationView, TargetResolveRequest
from motionile.modules.publishing.runtime import credits_value


def active_reservations(rig: PublicationRig, target_id: UUID) -> list[object]:
    return [
        item for item in rig.credit_store.reservations.values() if item.ref_id == target_id and item.status == "active"
    ]


def reserve_keys(rig: PublicationRig, target_id: UUID) -> list[str]:
    return [
        entry.idempotency_key
        for entry in rig.credit_store.ledger
        if entry.reason == "reserve" and entry.metadata.get("purposeId") == str(target_id)
    ]


async def test_a_target_published_after_its_reservation_was_swept_is_still_charged() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    await rig.release_reservations()
    assert await rig.wallet() == (1_000, 0)

    await rig.pump()

    target = rig.target(target_id)
    assert (target.status, target.credits_charged, target.credits_reserved) == ("published", 3, 3)
    assert await rig.wallet() == (997, 0)
    assert "uncollected" not in target.state


async def test_a_late_charge_the_wallet_cannot_cover_is_recorded_as_uncollected() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    await rig.release_reservations()
    await rig.ledger.reserve(AsyncSession(), ReserveCommand(USER, 1_000, "job", new_id(), "everything"))

    await rig.pump()

    target = rig.target(target_id)
    assert (target.status, target.credits_charged, target.state["uncollected"]) == ("published", 0, 3)
    assert [event.action for event in rig.world.audits][-1] == "publishing.credits_uncollected"
    admin = AdminPublishingService(
        rig.world.transaction,
        lambda _session: InMemoryAdminStore(rig.world),
        rig.world.publication_store,
        rig.dispatch,
        rig.clock,
        rig.world.record_audit,
    )
    statistics = await admin.statistics(30)
    assert (statistics.platforms[0].credits_uncollected, statistics.total_credits_uncollected) == (3, 3)


async def test_a_long_rate_limit_wait_extends_the_reservation_beyond_the_wait() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    rig.clock.advance(timedelta(days=2, hours=12))
    rig.script.fail_next(
        Stage.PUBLISH, ProviderCallError("daily quota", status_code=429, retry_after=timedelta(hours=24))
    )

    await rig.pump()

    assert rig.target(target_id).status == "pending"
    reservation = active_reservations(rig, target_id)[0]
    assert reservation.expires_at >= rig.clock.now() + timedelta(hours=24) + timedelta(days=1)  # type: ignore[attr-defined]
    assert await rig.wallet() == (1_000, 3)
    assert reserve_keys(rig, target_id)[-1].endswith(":reserve:2")

    await rig.run_next_delayed()

    assert rig.target(target_id).status == "published"
    assert await rig.wallet() == (997, 0)


async def test_a_wait_longer_than_a_day_is_capped() -> None:
    rig, view = await started()
    target_id = view.targets[0].id
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("quota", status_code=429, retry_after=timedelta(days=9)))

    await rig.pump()

    assert [item.delay for item in rig.dispatch.queue] == [timedelta(days=1)]
    assert rig.target(target_id).next_attempt_at == rig.clock.now() + timedelta(days=1)


async def test_reservation_keys_are_deterministic_per_target_and_generation() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    target_id = view.targets[0].id
    assert reserve_keys(rig, target_id) == [f"publication_target:{target_id}:reserve:1"]
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("bad", status_code=400))
    await rig.pump()

    await rig.flow.retry_target(USER, view.id, target_id)

    assert reserve_keys(rig, target_id) == [
        f"publication_target:{target_id}:reserve:1",
        f"publication_target:{target_id}:reserve:2",
    ]


async def test_committing_and_releasing_never_lock_the_reservation_row_before_the_wallet() -> None:
    rig, _ = await started((Platform.YOUTUBE, Platform.DEVTO), prices={Platform.YOUTUBE: 3, Platform.DEVTO: 2})
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("bad", status_code=400))

    await rig.pump()

    assert {target.status for target in rig.world.targets.values()} == {"failed", "published"}
    assert rig.credit_store.locked_reservation_reads == 0


async def test_retrying_an_unknown_target_does_not_count_its_own_reservation_against_the_wallet() -> None:
    rig = await funded_rig((Platform.YOUTUBE,), 3)
    rig.runtime.credits[Platform.YOUTUBE] = 3
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="16:9")
    await rig.flow.publish(USER, view.id)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("timeout", transport=True))
    await rig.pump()
    target_id = view.targets[0].id
    assert rig.target(target_id).status == "unknown"
    assert await rig.wallet() == (3, 3)

    resolved = await rig.flow.resolve_target(USER, view.id, target_id, TargetResolveRequest(outcome="retry"))

    assert resolved.targets[0].credits_reserved == 3
    assert await rig.wallet() == (3, 3)


async def test_the_render_part_is_charged_only_to_the_target_that_started_the_render() -> None:
    rig, view = await started(
        (Platform.YOUTUBE, Platform.LINKEDIN),
        prices={Platform.YOUTUBE: 1, Platform.LINKEDIN: 1},
        aspect="9:16",
    )
    assert sorted(target.credits_reserved for target in view.targets) == [6, 6]
    await rig.pump()
    rig.media.finish(rig.media.started[0][0], Aspect.PORTRAIT)

    await rig.pump(advance=True)

    charged = sorted(rig.target(target.id).credits_charged for target in view.targets)
    assert charged == [1, 6]
    assert await rig.wallet() == (993, 0)
    estimate = await rig.service.estimate(USER, view.id)
    assert estimate.held_credits >= estimate.total_credits


async def test_a_target_whose_rendition_turned_out_to_exist_releases_the_render_part() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 1}, aspect="9:16")
    assert view.targets[0].credits_reserved == 6
    job_render = next(iter(rig.media.renders))
    rig.media.renders[job_render].files.append(rig.media.file(job_render, Aspect.PORTRAIT))

    await rig.pump()

    target = rig.target(view.targets[0].id)
    assert (target.status, target.credits_charged, target.credits_reserved) == ("published", 1, 1)
    assert rig.media.started == []
    assert await rig.wallet() == (999, 0)


async def test_settled_targets_no_longer_count_as_reserved_in_the_publication_summary() -> None:
    rig, view = await started((Platform.YOUTUBE, Platform.LINKEDIN), prices={Platform.YOUTUBE: 3, Platform.LINKEDIN: 2})
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("bad", status_code=400))

    await rig.pump()

    shown: PublicationView = await rig.service.get(USER, view.id)
    failed = next(target for target in shown.targets if target.status.value == "failed")
    assert (failed.credits_reserved, failed.credits_charged) == (0, 0)
    assert shown.summary.credits_reserved == shown.summary.credits_charged


async def test_a_pending_target_whose_enqueue_was_lost_is_recovered_by_the_dispatcher() -> None:
    rig, view = await started()
    target_id = view.targets[0].id
    rig.dispatch.queue.clear()

    early = await rig.dispatcher.run_once()
    rig.stall()
    late = await rig.dispatcher.run_once()

    assert (early.recovered, late.recovered) == (0, 1)
    assert [(item.kind, item.target_id) for item in rig.dispatch.queue] == [("run", target_id)]
    await rig.pump()
    assert rig.target(target_id).status == "published"


def test_a_negative_credit_setting_is_clamped_to_zero() -> None:
    assert credits_value(Platform.X, -5) == 0
    assert credits_value(Platform.X, 4) == 4
