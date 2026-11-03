from datetime import timedelta

import pytest
from tests.fakes.platforms import articles, google, linkedin
from tests.fakes.platforms.wire import WorkerKilledError, killing_worker, timing_out
from tests.integration.publishing.scenarios import created_posts, fake_of, rejected
from tests.integration.publishing.support import FUNDS, PLATFORM_PRICE, PublishingRig

from motionile.modules.publishing import PublicationInsufficientCreditsError, PublicationNotCancellableError
from motionile.modules.publishing.domain import Platform, PublicationStatus, TargetStatus
from motionile.modules.publishing.scheduler import STALL_AFTER


async def test_a_scheduled_publication_holds_its_credits_and_starts_only_when_due(rig: PublishingRig) -> None:
    account = await rig.connect(Platform.DEVTO)
    due = rig.clock.now() + timedelta(hours=2)

    publication_id = await rig.publish([rig.target(Platform.DEVTO, account)], scheduled_at=due)

    scheduled = await rig.view(publication_id)
    early = await rig.dispatcher.run_once()
    assert scheduled.status is PublicationStatus.SCHEDULED
    assert scheduled.scheduled_at == due
    assert rig.dispatch.queue == []
    assert await rig.wallet() == (FUNDS, PLATFORM_PRICE)
    assert (early.started, early.recovered) == (0, 0)
    assert created_posts(rig.world, Platform.DEVTO) == 0

    rig.clock.advance(timedelta(hours=2, minutes=1))
    started = await rig.dispatcher.run_once()
    await rig.pump()

    done = await rig.view(publication_id)
    assert started.started == 1
    assert done.status is PublicationStatus.COMPLETED
    assert done.targets[0].status is TargetStatus.PUBLISHED
    assert await rig.wallet() == (FUNDS - PLATFORM_PRICE, 0)


async def test_the_dispatcher_starts_a_due_publication_once(rig: PublishingRig) -> None:
    account = await rig.connect(Platform.DEVTO)
    await rig.publish([rig.target(Platform.DEVTO, account)], scheduled_at=rig.clock.now() + timedelta(hours=1))
    rig.clock.advance(timedelta(hours=1, minutes=1))

    first = await rig.dispatcher.run_once()
    second = await rig.dispatcher.run_once()
    await rig.pump()

    assert (first.started, second.started) == (1, 0)
    assert created_posts(rig.world, Platform.DEVTO) == 1


async def test_a_scheduled_publication_can_be_cancelled_and_releases_its_reservation(rig: PublishingRig) -> None:
    account = await rig.connect(Platform.DEVTO)
    publication_id = await rig.publish(
        [rig.target(Platform.DEVTO, account)], scheduled_at=rig.clock.now() + timedelta(hours=3)
    )
    held = await rig.wallet()

    cancelled = await rig.flow.cancel(rig.owner, publication_id)

    rig.clock.advance(timedelta(hours=4))
    report = await rig.dispatcher.run_once()
    assert held == (FUNDS, PLATFORM_PRICE)
    assert cancelled.status is PublicationStatus.CANCELLED
    assert [target.status for target in cancelled.targets] == [TargetStatus.CANCELLED]
    assert await rig.wallet() == (FUNDS, 0)
    assert await rig.reservation_statuses(publication_id) == ["released"]
    assert report.started == 0
    assert [request for request in rig.world.devto.requests if request.method != "GET"] == []
    assert created_posts(rig.world, Platform.DEVTO) == 0


async def test_a_publication_that_already_started_cannot_be_cancelled(rig: PublishingRig) -> None:
    account = await rig.connect(Platform.DEVTO)
    publication_id = await rig.publish([rig.target(Platform.DEVTO, account)])

    with pytest.raises(PublicationNotCancellableError):
        await rig.flow.cancel(rig.owner, publication_id)

    assert (await rig.view(publication_id)).status is PublicationStatus.PUBLISHING


async def test_a_target_whose_worker_died_is_started_again_by_the_dispatcher(rig: PublishingRig) -> None:
    account = await rig.connect(Platform.YOUTUBE)
    rig.world.google.faults.inject(google.OP_CHUNK, killing_worker(), after_effect=True, skip=1)
    publication_id = await rig.publish([rig.target(Platform.YOUTUBE, account)])
    with pytest.raises(WorkerKilledError):
        await rig.execute(rig.first("run"))
    nothing = await rig.dispatcher.run_once()
    rig.clock.advance(STALL_AFTER + timedelta(minutes=1))

    recovered = await rig.dispatcher.run_once()
    await rig.pump()

    done = await rig.only_target(publication_id)
    assert (nothing.recovered, recovered.recovered) == (0, 1)
    assert done.status is TargetStatus.PUBLISHED
    assert rig.world.google.bytes_received == rig.media.asset.size
    assert len(rig.world.google.videos) == 1


async def test_the_credits_of_each_target_settle_independently_in_a_mixed_publication(rig: PublishingRig) -> None:
    youtube = await rig.connect(Platform.YOUTUBE)
    devto = await rig.connect(Platform.DEVTO)
    hashnode = await rig.connect(Platform.HASHNODE)
    linkedin_account = await rig.connect(Platform.LINKEDIN)
    fake_of(rig.world, Platform.DEVTO).faults.inject(articles.OP_DEVTO_CREATE, rejected(Platform.DEVTO))
    rig.world.linkedin.faults.inject(linkedin.OP_POST, timing_out(), after_effect=True)
    publication_id = await rig.publish(
        [
            rig.target(Platform.YOUTUBE, youtube),
            rig.target(Platform.DEVTO, devto),
            rig.target(Platform.HASHNODE, hashnode),
            rig.target(Platform.LINKEDIN, linkedin_account),
        ]
    )
    reserved = await rig.wallet()
    held = await rig.reservation_statuses(publication_id)

    await rig.pump(advance=True)

    view = await rig.view(publication_id)
    by_platform = {target.platform: target for target in view.targets}
    assert reserved == (FUNDS, 4 * PLATFORM_PRICE)
    assert held == ["active"] * 4
    assert view.status is PublicationStatus.PARTIALLY_FAILED
    assert by_platform[Platform.YOUTUBE].credits_charged == PLATFORM_PRICE
    assert by_platform[Platform.HASHNODE].credits_charged == PLATFORM_PRICE
    assert by_platform[Platform.DEVTO].status is TargetStatus.FAILED
    assert by_platform[Platform.DEVTO].credits_charged == 0
    assert by_platform[Platform.LINKEDIN].status is TargetStatus.UNKNOWN
    assert by_platform[Platform.LINKEDIN].credits_charged == 0
    assert await rig.wallet() == (FUNDS - 2 * PLATFORM_PRICE, 0)
    assert sorted(await rig.reservation_statuses(publication_id)) == ["committed", "committed", "released", "released"]
    deltas = await rig.rows(
        "SELECT COALESCE(sum(delta), 0) AS delta, COALESCE(sum(reserved_delta), 0) AS held FROM credit_ledger "
        "WHERE user_id = :u",
        u=rig.owner,
    )
    assert (int(deltas[0]["delta"]), int(deltas[0]["held"])) == (FUNDS - 2 * PLATFORM_PRICE, 0)


async def test_a_publication_the_wallet_cannot_cover_reserves_nothing(rig: PublishingRig) -> None:
    devto = await rig.connect(Platform.DEVTO)
    hashnode = await rig.connect(Platform.HASHNODE)
    rig.runtime.credits[Platform.HASHNODE] = FUNDS + 1
    publication_id = await rig.create([rig.target(Platform.DEVTO, devto), rig.target(Platform.HASHNODE, hashnode)])

    with pytest.raises(PublicationInsufficientCreditsError):
        await rig.flow.publish(rig.owner, publication_id)

    assert await rig.wallet() == (FUNDS, 0)
    assert (await rig.view(publication_id)).status is PublicationStatus.DRAFT
    assert rig.dispatch.queue == []


async def test_a_target_retried_after_a_failure_takes_a_new_reservation(rig: PublishingRig) -> None:
    account = await rig.connect(Platform.DEVTO)
    rig.world.devto.faults.inject(articles.OP_DEVTO_CREATE, rejected(Platform.DEVTO))
    publication_id = await rig.publish([rig.target(Platform.DEVTO, account)])
    await rig.pump(advance=True)
    failed = await rig.only_target(publication_id)

    await rig.flow.retry_target(rig.owner, publication_id, failed.id)
    held = await rig.wallet()
    await rig.pump(advance=True)

    done = await rig.only_target(publication_id)
    assert failed.status is TargetStatus.FAILED
    assert held == (FUNDS, PLATFORM_PRICE)
    assert done.status is TargetStatus.PUBLISHED
    assert await rig.wallet() == (FUNDS - PLATFORM_PRICE, 0)
    assert sorted(await rig.reservation_statuses(publication_id)) == ["committed", "released"]
