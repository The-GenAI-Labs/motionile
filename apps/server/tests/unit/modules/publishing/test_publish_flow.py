from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.publications import OTHER_USER, PublicationRig
from tests.fakes.publishing import USER
from tests.unit.modules.publishing.engine_support import create, funded_rig

from motionile.core.ids import new_id
from motionile.modules.credits import ReserveCommand
from motionile.modules.media import Aspect
from motionile.modules.publishing.domain import Platform, PublicationStatus, TargetResolution, TargetStatus
from motionile.modules.publishing.exceptions import (
    PublicationInsufficientCreditsError,
    PublicationInvalidError,
    PublicationNotCancellableError,
    PublicationNotFoundError,
    PublicationNotPublishableError,
    PublicationTargetNotFoundError,
    TargetNotResolvableError,
    TargetNotRetryableError,
)
from motionile.modules.publishing.providers import ProviderCallError, Stage
from motionile.modules.publishing.publication_schemas import PublicationView, TargetResolveRequest


async def prepared(
    platforms: tuple[Platform, ...] = (Platform.YOUTUBE, Platform.DEVTO),
    *,
    prices: dict[Platform, int] | None = None,
    funds: int = 1_000,
    **create_fields: Any,
) -> tuple[PublicationRig, PublicationView]:
    rig = await funded_rig(platforms, funds)
    rig.runtime.credits.update(prices or {})
    job = rig.add_job()
    accounts = [rig.add_account(platform) for platform in platforms]
    view = await create(rig, job, accounts, aspect="16:9", **create_fields)
    return rig, view


async def test_publishing_now_reserves_credits_per_target_and_starts_only_the_roots() -> None:
    rig, view = await prepared(prices={Platform.YOUTUBE: 3, Platform.DEVTO: 2})

    published = await rig.flow.publish(USER, view.id)

    assert published.status is PublicationStatus.PUBLISHING
    assert published.started_at == rig.clock.now()
    assert {t.platform: t.credits_reserved for t in published.targets} == {Platform.YOUTUBE: 3, Platform.DEVTO: 2}
    assert await rig.wallet() == (1_000, 5)
    roots = [t.id for t in published.targets if t.platform is Platform.YOUTUBE]
    assert [item.target_id for item in rig.dispatch.queue] == roots
    assert rig.feed.types()[-1] == "publication.publishing"


async def test_publishing_without_enough_credits_reserves_nothing() -> None:
    rig, view = await prepared(prices={Platform.YOUTUBE: 30, Platform.DEVTO: 30}, funds=40)

    with pytest.raises(PublicationInsufficientCreditsError) as refused:
        await rig.flow.publish(USER, view.id)

    assert refused.value.extensions == {"available": 40, "required": 60, "shortfall": 20}
    assert await rig.wallet() == (40, 0)
    assert rig.publication(view.id).status == "draft"
    assert rig.dispatch.queue == []


async def test_publishing_an_invalid_draft_lists_the_errors_per_target() -> None:
    rig, view = await prepared(platforms=(Platform.YOUTUBE,))
    rig.set_spec(Platform.YOUTUBE, aspects=["16:9"], title_max_chars=100, caption_max_chars=5)

    with pytest.raises(PublicationInvalidError) as invalid:
        await rig.flow.publish(USER, view.id)

    assert [(error.type, error.field.rsplit(".", 1)[-1]) for error in invalid.value.errors] == [
        ("caption_too_long", "caption")
    ]
    assert rig.publication(view.id).status == "draft"
    assert await rig.wallet() == (1_000, 0)


async def test_only_a_draft_can_be_published_and_only_by_its_owner() -> None:
    rig, view = await prepared(platforms=(Platform.YOUTUBE,))
    await rig.flow.publish(USER, view.id)

    with pytest.raises(PublicationNotPublishableError):
        await rig.flow.publish(USER, view.id)
    with pytest.raises(PublicationNotFoundError):
        await rig.flow.publish(OTHER_USER, view.id)


async def test_a_future_schedule_reserves_credits_and_waits() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    rig.runtime.credits[Platform.YOUTUBE] = 4
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    when = rig.clock.now() + timedelta(hours=6)
    view = await create(rig, job, [account], aspect="16:9", scheduled_at=when)

    scheduled = await rig.flow.publish(USER, view.id)

    assert scheduled.status is PublicationStatus.SCHEDULED
    assert scheduled.scheduled_at == when
    assert scheduled.started_at is None
    assert await rig.wallet() == (1_000, 4)
    assert rig.dispatch.queue == []
    reservation = next(iter(rig.credit_store.reservations.values()))
    assert reservation.expires_at > when + timedelta(days=2)


async def test_cancelling_a_scheduled_publication_releases_every_reservation() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    rig.runtime.credits[Platform.YOUTUBE] = 4
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="16:9", scheduled_at=rig.clock.now() + timedelta(hours=6))
    await rig.flow.publish(USER, view.id)

    cancelled = await rig.flow.cancel(USER, view.id)

    assert cancelled.status is PublicationStatus.CANCELLED
    assert cancelled.cancelled_at == rig.clock.now()
    assert [target.status for target in cancelled.targets] == [TargetStatus.CANCELLED]
    assert await rig.wallet() == (1_000, 0)
    with pytest.raises(PublicationNotCancellableError):
        await rig.flow.cancel(USER, view.id)


async def test_a_draft_can_be_cancelled_but_a_running_publication_cannot() -> None:
    rig, view = await prepared(platforms=(Platform.YOUTUBE,))
    other, running = await prepared(platforms=(Platform.YOUTUBE,))
    await other.flow.publish(USER, running.id)

    cancelled = await rig.flow.cancel(USER, view.id)

    assert cancelled.status is PublicationStatus.CANCELLED
    with pytest.raises(PublicationNotCancellableError):
        await other.flow.cancel(USER, running.id)
    with pytest.raises(PublicationNotFoundError):
        await rig.flow.cancel(OTHER_USER, view.id)


async def test_the_dispatcher_starts_due_scheduled_publications_only() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    rig.runtime.credits[Platform.YOUTUBE] = 2
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="16:9", scheduled_at=rig.clock.now() + timedelta(hours=1))
    await rig.flow.publish(USER, view.id)

    early = await rig.dispatcher.run_once()
    rig.clock.advance(timedelta(hours=1, minutes=1))
    due = await rig.dispatcher.run_once()

    assert (early.started, due.started) == (0, 1)
    assert rig.publication(view.id).status == "publishing"
    assert [item.kind for item in rig.dispatch.queue] == ["run"]


async def test_the_dispatcher_leaves_scheduled_publications_alone_when_the_scheduler_is_off() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="16:9", scheduled_at=rig.clock.now() + timedelta(hours=1))
    await rig.flow.publish(USER, view.id)
    rig.runtime.limits_value = replace(rig.runtime.limits_value, scheduler_enabled=False)
    rig.clock.advance(timedelta(hours=2))

    report = await rig.dispatcher.run_once()

    assert report.started == 0
    assert rig.publication(view.id).status == "scheduled"


async def test_a_scheduled_start_reserves_again_and_fails_what_the_wallet_can_no_longer_pay() -> None:
    rig = await funded_rig((Platform.YOUTUBE, Platform.DEVTO), 10)
    rig.runtime.credits.update({Platform.YOUTUBE: 4, Platform.DEVTO: 4})
    job = rig.add_job()
    accounts = [rig.add_account(Platform.YOUTUBE), rig.add_account(Platform.DEVTO)]
    view = await create(rig, job, accounts, aspect="16:9", scheduled_at=rig.clock.now() + timedelta(hours=1))
    await rig.flow.publish(USER, view.id)
    await rig.release_reservations()
    await rig.ledger.reserve(AsyncSession(), ReserveCommand(USER, 3, "job", new_id(), "elsewhere"))
    rig.clock.advance(timedelta(hours=1, minutes=1))

    started = await rig.flow.start_scheduled(USER, view.id)

    assert started
    statuses = sorted(target.status for target in rig.world.targets.values())
    assert statuses == ["failed", "pending"]
    failed = next(target for target in rig.world.targets.values() if target.status == "failed")
    assert failed.last_error_code == "insufficient_credits"
    assert await rig.wallet() == (10, 7)


async def failed_target(rig: PublicationRig, view: PublicationView) -> UUID:
    await rig.flow.publish(USER, view.id)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("bad caption", status_code=400, platform_code="invalid"))
    await rig.pump()
    youtube = next(t.id for t in view.targets if t.platform is Platform.YOUTUBE)
    assert rig.target(youtube).status == "failed"
    return youtube


async def test_retrying_a_failed_target_reserves_credits_again_and_restarts_the_publication() -> None:
    rig, view = await prepared(prices={Platform.YOUTUBE: 3, Platform.DEVTO: 0})
    youtube = await failed_target(rig, view)
    assert await rig.wallet() == (1_000, 0)
    assert rig.publication(view.id).status == "partially_failed"

    retried = await rig.flow.retry_target(USER, view.id, youtube)

    target = next(t for t in retried.targets if t.id == youtube)
    assert target.status is TargetStatus.PENDING
    assert (target.attempts, target.credits_reserved, target.credits_charged, target.last_error) == (0, 3, 0, None)
    assert retried.status is PublicationStatus.PUBLISHING
    assert retried.completed_at is None
    assert await rig.wallet() == (1_000, 3)
    assert [item.target_id for item in rig.dispatch.queue] == [youtube]


async def test_retry_needs_a_failed_target_enough_credits_and_the_owner() -> None:
    rig, view = await prepared(prices={Platform.YOUTUBE: 3})
    youtube = await failed_target(rig, view)
    devto = next(t.id for t in view.targets if t.platform is Platform.DEVTO)

    with pytest.raises(TargetNotRetryableError):
        await rig.flow.retry_target(USER, view.id, devto)
    with pytest.raises(PublicationNotFoundError):
        await rig.flow.retry_target(OTHER_USER, view.id, youtube)
    with pytest.raises(PublicationTargetNotFoundError):
        await rig.flow.retry_target(USER, view.id, UUID(int=9))
    await rig.grant(OTHER_USER, 1)
    rig.runtime.credits[Platform.YOUTUBE] = 5_000
    with pytest.raises(PublicationInsufficientCreditsError):
        await rig.flow.retry_target(USER, view.id, youtube)
    assert rig.target(youtube).status == "failed"


async def test_retry_charges_a_render_only_rendition_that_is_still_missing() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    rig.runtime.credits[Platform.YOUTUBE] = 1
    job = rig.add_job(aspects=(Aspect.LANDSCAPE,))
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="9:16")
    published = await rig.flow.publish(USER, view.id)
    assert published.targets[0].credits_reserved == 6
    await rig.pump()
    rig.media.fail(rig.media.started[0][0])
    await rig.run_next_delayed()
    target_id = view.targets[0].id
    assert rig.target(target_id).status == "failed"
    assert await rig.wallet() == (1_000, 0)

    retried = await rig.flow.retry_target(USER, view.id, target_id)

    assert retried.targets[0].credits_reserved == 6
    assert await rig.wallet() == (1_000, 6)


async def unknown_target(rig: PublicationRig, view: PublicationView) -> UUID:
    await rig.flow.publish(USER, view.id)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("timed out", transport=True))
    await rig.pump()
    youtube = next(t.id for t in view.targets if t.platform is Platform.YOUTUBE)
    assert rig.target(youtube).status == "unknown"
    return youtube


async def test_marking_an_unknown_target_published_records_the_link_and_charges_it() -> None:
    rig, view = await prepared(platforms=(Platform.YOUTUBE,), prices={Platform.YOUTUBE: 3})
    youtube = await unknown_target(rig, view)
    await rig.run_next_delayed()
    assert await rig.wallet() == (1_000, 0)

    resolved = await rig.flow.resolve_target(
        USER, view.id, youtube, TargetResolveRequest(outcome="published", url="https://youtube.example/watch?v=1")
    )

    target = resolved.targets[0]
    assert target.status is TargetStatus.PUBLISHED
    assert target.resolution is TargetResolution.USER_MARKED_PUBLISHED
    assert target.external_url == "https://youtube.example/watch?v=1"
    assert (target.credits_charged, resolved.status) == (3, PublicationStatus.COMPLETED)
    assert await rig.wallet() == (997, 0)


async def test_retrying_an_unknown_target_accepts_the_risk_and_starts_over() -> None:
    rig, view = await prepared(platforms=(Platform.YOUTUBE,), prices={Platform.YOUTUBE: 3})
    youtube = await unknown_target(rig, view)

    resolved = await rig.flow.resolve_target(USER, view.id, youtube, TargetResolveRequest(outcome="retry"))

    target = resolved.targets[0]
    assert target.status is TargetStatus.PENDING
    assert target.resolution is TargetResolution.USER_RETRIED
    assert target.credits_reserved == 3
    assert resolved.status is PublicationStatus.PUBLISHING
    assert await rig.wallet() == (1_000, 3)


async def test_only_an_unknown_target_of_the_owner_can_be_resolved() -> None:
    rig, view = await prepared(platforms=(Platform.YOUTUBE,))
    await rig.flow.publish(USER, view.id)
    target = view.targets[0].id
    request = TargetResolveRequest(outcome="published", url="https://example.com/post")

    with pytest.raises(TargetNotResolvableError):
        await rig.flow.resolve_target(USER, view.id, target, request)
    with pytest.raises(PublicationNotFoundError):
        await rig.flow.resolve_target(OTHER_USER, view.id, target, request)
