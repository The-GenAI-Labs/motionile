from uuid import UUID

import pytest
from tests.fakes.platforms import articles, google, linkedin
from tests.fakes.platforms.wire import timing_out
from tests.integration.publishing.scenarios import created_posts, rate_limited
from tests.integration.publishing.support import FUNDS, PLATFORM_PRICE, VIDEO_SIZE, PublishingRig

from motionile.modules.publishing import TargetNotResolvableError
from motionile.modules.publishing.domain import Platform, PublicationStatus, TargetStatus
from motionile.modules.publishing.publication_schemas import TargetResolveRequest, TargetView

MANUAL_URL = "https://dev.to/motionile_dev/published-by-hand-1234"


async def devto_left_unknown(rig: PublishingRig) -> tuple[UUID, TargetView]:
    account = await rig.connect(Platform.DEVTO)
    rig.world.devto.faults.inject(articles.OP_DEVTO_CREATE, timing_out())
    publication_id = await rig.publish([rig.target(Platform.DEVTO, account)])
    await rig.pump(advance=True)
    return publication_id, await rig.only_target(publication_id)


async def test_a_timeout_the_platform_cannot_confirm_leaves_the_target_unknown_and_frees_the_credits(
    rig: PublishingRig,
) -> None:
    publication_id, target = await devto_left_unknown(rig)

    view = await rig.view(publication_id)
    assert target.status is TargetStatus.UNKNOWN
    assert target.reconcile_attempts == 2
    assert target.unknown_since is not None
    assert target.external_post_id is None
    assert created_posts(rig.world, Platform.DEVTO) == 0
    assert view.status is not PublicationStatus.PUBLISHING
    assert await rig.wallet() == (FUNDS, 0)
    assert await rig.reservation_statuses(publication_id) == ["released"]
    assert len(rig.notifier.finished_summaries) == 1
    assert rig.notifier.finished_summaries[0].lines[0].status == "unknown"


async def test_the_status_check_runs_immediately_and_once_more_after_the_configured_delay(
    rig: PublishingRig,
) -> None:
    account = await rig.connect(Platform.DEVTO)
    rig.world.devto.faults.inject(articles.OP_DEVTO_CREATE, timing_out())
    await rig.publish([rig.target(Platform.DEVTO, account)])

    await rig.pump()

    kinds = [(item.kind, item.delay) for item in rig.dispatch.queue]
    assert kinds == [("reconcile", rig.runtime.limits_value.reconcile_delay)]
    listings = [request for request in rig.world.devto.requests if request.path == "/api/articles/me/all"]
    assert len(listings) == 1


async def test_the_user_can_mark_an_unknown_target_as_published_with_a_link_and_it_is_charged_late(
    rig: PublishingRig,
) -> None:
    publication_id, target = await devto_left_unknown(rig)

    await rig.flow.resolve_target(
        rig.owner, publication_id, target.id, TargetResolveRequest(outcome="published", url=MANUAL_URL)
    )

    resolved = await rig.only_target(publication_id)
    assert resolved.status is TargetStatus.PUBLISHED
    assert resolved.resolution is not None
    assert resolved.resolution.value == "user_marked_published"
    assert resolved.external_url == MANUAL_URL
    assert (resolved.credits_reserved, resolved.credits_charged) == (PLATFORM_PRICE, PLATFORM_PRICE)
    assert await rig.wallet() == (FUNDS - PLATFORM_PRICE, 0)
    assert sorted(await rig.reservation_statuses(publication_id)) == ["committed", "released"]
    assert (await rig.view(publication_id)).status is PublicationStatus.COMPLETED


async def test_the_user_can_retry_an_unknown_target_with_a_new_reservation_and_it_publishes_once(
    rig: PublishingRig,
) -> None:
    publication_id, target = await devto_left_unknown(rig)

    await rig.flow.resolve_target(rig.owner, publication_id, target.id, TargetResolveRequest(outcome="retry"))
    requeued = await rig.only_target(publication_id)
    held = await rig.wallet()
    await rig.pump(advance=True)

    done = await rig.only_target(publication_id)
    assert requeued.status is TargetStatus.PENDING
    assert held == (FUNDS, PLATFORM_PRICE)
    assert done.status is TargetStatus.PUBLISHED
    assert done.resolution is not None
    assert done.resolution.value == "user_retried"
    assert created_posts(rig.world, Platform.DEVTO) == 1
    assert await rig.wallet() == (FUNDS - PLATFORM_PRICE, 0)


async def test_a_resolved_target_cannot_be_resolved_again(rig: PublishingRig) -> None:
    publication_id, target = await devto_left_unknown(rig)
    request = TargetResolveRequest(outcome="published", url=MANUAL_URL)
    await rig.flow.resolve_target(rig.owner, publication_id, target.id, request)

    with pytest.raises(TargetNotResolvableError):
        await rig.flow.resolve_target(rig.owner, publication_id, target.id, request)


async def test_a_linkedin_member_post_cannot_be_found_again_so_the_user_decides(rig: PublishingRig) -> None:
    account = await rig.connect(Platform.LINKEDIN)
    rig.world.linkedin.faults.inject(linkedin.OP_POST, timing_out(), after_effect=True)
    publication_id = await rig.publish([rig.target(Platform.LINKEDIN, account)])

    await rig.pump(advance=True)

    target = await rig.only_target(publication_id)
    assert target.status is TargetStatus.UNKNOWN
    assert created_posts(rig.world, Platform.LINKEDIN) == 1
    marked = "https://www.linkedin.com/feed/update/urn:li:share:manual/"
    await rig.flow.resolve_target(
        rig.owner, publication_id, target.id, TargetResolveRequest(outcome="published", url=marked)
    )
    assert (await rig.only_target(publication_id)).external_url == marked
    assert await rig.wallet() == (FUNDS - PLATFORM_PRICE, 0)


async def test_a_timeout_after_the_final_upload_chunk_resumes_without_sending_the_video_again(
    rig: PublishingRig,
) -> None:
    account = await rig.connect(Platform.YOUTUBE)
    rig.world.google.faults.inject(google.OP_CHUNK, timing_out(), after_effect=True, skip=3)
    publication_id = await rig.publish([rig.target(Platform.YOUTUBE, account)])

    await rig.pump(advance=True)

    target = await rig.only_target(publication_id)
    assert (target.status, target.attempts) == (TargetStatus.PUBLISHED, 2)
    assert rig.world.google.bytes_received == VIDEO_SIZE
    assert len(rig.world.google.videos) == 1
    assert len(rig.world.google.calls("PUT", "/upload/youtube/v3/videos")) == 6


async def test_a_token_that_expired_while_the_target_waited_is_refreshed_before_the_retry(
    rig: PublishingRig,
) -> None:
    rig.world.google.token_lifetime_seconds = 600
    account = await rig.connect(Platform.YOUTUBE)
    rig.world.google.faults.inject(google.OP_INIT, rate_limited(Platform.YOUTUBE))
    publication_id = await rig.publish([rig.target(Platform.YOUTUBE, account)])
    await rig.pump()
    before = await rig.stored_tokens(account.id)

    await rig.pump(advance=True)

    after = await rig.stored_tokens(account.id)
    assert (await rig.only_target(publication_id)).status is TargetStatus.PUBLISHED
    assert after.access_token.get_secret_value() != before.access_token.get_secret_value()
    assert len([request for request in rig.world.google.requests if request.path == "/token"]) == 2
    requests = rig.world.google.requests
    refreshed_at = max(index for index, request in enumerate(requests) if b"grant_type=refresh_token" in request.body)
    assert {request.bearer for request in requests[refreshed_at + 1 :] if request.bearer} == {
        after.access_token.get_secret_value()
    }
