from datetime import timedelta

import pytest
from sqlalchemy import text
from tests.fakes.platforms.wire import respond, timing_out
from tests.integration.publishing.scenarios import (
    ARTICLE_PLATFORMS,
    CREATE_OPERATIONS,
    INIT_OPERATIONS,
    VIDEO_PLATFORMS,
    created_posts,
    fake_of,
    rate_limited,
    rejected,
    revoke_at_platform,
)
from tests.integration.publishing.support import FUNDS, PLATFORM_PRICE, PublishingRig

from motionile.modules.publishing.domain import Platform, PublicationStatus, TargetStatus
from motionile.modules.publishing.providers import ErrorClass

EVERY_PLATFORM = [*VIDEO_PLATFORMS, *ARTICLE_PLATFORMS]
SHORT_LIVED_PLATFORMS = [Platform.YOUTUBE, Platform.BLOGGER, Platform.X, Platform.TIKTOK, Platform.LINKEDIN]


def named(platform: Platform) -> str:
    return platform.value


@pytest.mark.parametrize("platform", EVERY_PLATFORM, ids=named)
async def test_a_rate_limited_target_waits_for_the_hinted_time_and_then_publishes(
    rig: PublishingRig, platform: Platform
) -> None:
    account = await rig.connect(platform)
    fake = fake_of(rig.world, platform)
    fake.faults.inject(INIT_OPERATIONS[platform], rate_limited(platform))
    publication_id = await rig.publish([rig.target(platform, account)])
    started = rig.clock.now()

    await rig.pump()

    waiting = await rig.only_target(publication_id)
    assert waiting.status is TargetStatus.PENDING
    assert waiting.error_class is ErrorClass.RATE_LIMITED
    assert waiting.next_attempt_at is not None
    wait = waiting.next_attempt_at - started
    assert timedelta(seconds=60) <= wait <= timedelta(hours=24)
    assert [item.delay for item in rig.dispatch.queue] == [wait]
    assert created_posts(rig.world, platform) == 0
    assert await rig.wallet() == (FUNDS, PLATFORM_PRICE)

    requests = len(fake.requests)
    await rig.execute(rig.dispatch.queue.pop())
    assert len(fake.requests) == requests
    assert [item.delay for item in rig.dispatch.queue] == [wait]

    await rig.pump(advance=True)

    done = await rig.only_target(publication_id)
    assert done.status is TargetStatus.PUBLISHED
    assert created_posts(rig.world, platform) == 1
    assert await rig.wallet() == (FUNDS - PLATFORM_PRICE, 0)


@pytest.mark.parametrize("platform", VIDEO_PLATFORMS, ids=named)
async def test_a_server_error_before_the_post_exists_is_retried_with_backoff(
    rig: PublishingRig, platform: Platform
) -> None:
    account = await rig.connect(platform)
    fake_of(rig.world, platform).faults.inject(INIT_OPERATIONS[platform], respond(503))
    publication_id = await rig.publish([rig.target(platform, account)])

    await rig.pump()

    waiting = await rig.only_target(publication_id)
    assert waiting.status is TargetStatus.PENDING
    assert waiting.error_class is ErrorClass.TRANSIENT
    assert waiting.attempts == 1
    assert [item.delay for item in rig.dispatch.queue] == [timedelta(seconds=30)]

    await rig.pump(advance=True)

    done = await rig.only_target(publication_id)
    assert (done.status, done.attempts) == (TargetStatus.PUBLISHED, 2)
    assert created_posts(rig.world, platform) == 1


@pytest.mark.parametrize("platform", EVERY_PLATFORM, ids=named)
async def test_a_validation_rejection_fails_the_target_once_and_releases_its_credits(
    rig: PublishingRig, platform: Platform
) -> None:
    account = await rig.connect(platform)
    fake_of(rig.world, platform).faults.inject(INIT_OPERATIONS[platform], rejected(platform))
    publication_id = await rig.publish([rig.target(platform, account)])

    await rig.pump(advance=True)

    view = await rig.view(publication_id)
    target = view.targets[0]
    assert view.status is PublicationStatus.FAILED
    assert (target.status, target.error_class, target.attempts) == (TargetStatus.FAILED, ErrorClass.VALIDATION, 1)
    assert target.last_error
    assert target.external_post_id is None
    assert created_posts(rig.world, platform) == 0
    assert await rig.wallet() == (FUNDS, 0)
    assert await rig.reservation_statuses(publication_id) == ["released"]
    assert len(rig.notifier.finished_summaries) == 1


@pytest.mark.parametrize("platform", EVERY_PLATFORM, ids=named)
async def test_a_token_the_platform_no_longer_accepts_fails_the_target_and_flags_the_account(
    rig: PublishingRig, platform: Platform
) -> None:
    account = await rig.connect(platform)
    publication_id = await rig.publish([rig.target(platform, account)])
    revoke_at_platform(rig.world, platform)

    await rig.pump(advance=True)

    view = await rig.view(publication_id)
    target = view.targets[0]
    assert view.status is PublicationStatus.FAILED
    assert (target.status, target.error_class) == (TargetStatus.FAILED, ErrorClass.AUTH)
    assert await rig.scalar("SELECT status FROM connected_accounts WHERE id = :id", id=account.id) == "expired"
    assert [(event.account_id, event.status) for event in rig.events] == [(account.id, "expired")]
    assert await rig.wallet() == (FUNDS, 0)
    assert await rig.reservation_statuses(publication_id) == ["released"]


@pytest.mark.parametrize("platform", SHORT_LIVED_PLATFORMS, ids=named)
async def test_a_token_about_to_expire_is_refreshed_before_the_platform_is_called(
    rig: PublishingRig, platform: Platform
) -> None:
    fake = fake_of(rig.world, platform)
    credentials = {
        Platform.YOUTUBE: rig.world.google.credentials,
        Platform.BLOGGER: rig.world.google.credentials,
        Platform.X: rig.world.x.credentials,
        Platform.TIKTOK: rig.world.tiktok.credentials,
        Platform.LINKEDIN: rig.world.linkedin.credentials,
    }[platform]
    rig.world.linkedin.issue_refresh_tokens = True
    credentials.lifetime_seconds = 60
    rig.world.google.token_lifetime_seconds = 60
    account = await rig.connect(platform)
    credentials.lifetime_seconds = 3600
    before = await rig.stored_tokens(account.id)
    publication_id = await rig.publish([rig.target(platform, account)])

    await rig.pump()

    target = await rig.only_target(publication_id)
    after = await rig.stored_tokens(account.id)
    refreshes = [request for request in fake.requests if b"grant_type=refresh_token" in request.body]
    assert target.status is TargetStatus.PUBLISHED
    assert len(refreshes) == 1
    assert after.access_token.get_secret_value() != before.access_token.get_secret_value()
    assert [request.bearer for request in fake.requests if request.bearer][-1] == after.access_token.get_secret_value()
    assert credentials.lookup(after.access_token.get_secret_value()) is not None


RESOLVABLE = [
    pytest.param(platform, "default", id=platform.value)
    for platform in EVERY_PLATFORM
    if platform not in {Platform.YOUTUBE, Platform.LINKEDIN}
]
RESOLVABLE.append(pytest.param(Platform.LINKEDIN, "pages", id="linkedin-page"))


@pytest.mark.parametrize(("platform", "variant"), RESOLVABLE)
async def test_a_timeout_after_the_post_was_created_is_resolved_by_looking_the_post_up(
    rig: PublishingRig, platform: Platform, variant: str
) -> None:
    account = await rig.connect(platform, variant=variant) if variant != "default" else await rig.connect(platform)
    rig.world.tiktok.status_polls = 0
    fake_of(rig.world, platform).faults.inject(
        CREATE_OPERATIONS[platform], timing_out(), after_effect=platform is not Platform.TIKTOK
    )
    publication_id = await rig.publish([rig.target(platform, account)])

    await rig.pump()

    view = await rig.view(publication_id)
    target = view.targets[0]
    assert target.status is TargetStatus.PUBLISHED
    assert target.resolution is not None
    assert target.resolution.value == "fetch_status"
    assert created_posts(rig.world, platform) == 1
    assert view.status is PublicationStatus.COMPLETED
    assert await rig.wallet() == (FUNDS - PLATFORM_PRICE, 0)
    assert await rig.reservation_statuses(publication_id) == ["committed"]
    assert len(rig.notifier.finished_summaries) == 1


@pytest.mark.parametrize(
    "platform", [Platform.DEVTO, Platform.WORDPRESS, Platform.INSTAGRAM, Platform.THREADS], ids=named
)
async def test_a_server_error_after_the_post_was_created_is_treated_like_a_timeout(
    rig: PublishingRig, platform: Platform
) -> None:
    account = await rig.connect(platform)
    fake_of(rig.world, platform).faults.inject(CREATE_OPERATIONS[platform], respond(502), after_effect=True)
    publication_id = await rig.publish([rig.target(platform, account)])

    await rig.pump()

    target = await rig.only_target(publication_id)
    assert target.status is TargetStatus.PUBLISHED
    assert target.resolution is not None
    assert target.resolution.value == "fetch_status"
    assert created_posts(rig.world, platform) == 1


SECOND_DEVTO_KEY = "devto-second-api-key-for-tests-9d1e7b3a"


async def test_the_hourly_limit_in_the_platform_spec_defers_the_target_that_exceeds_it(rig: PublishingRig) -> None:
    rig.world.devto.keys[SECOND_DEVTO_KEY] = 4243
    async with rig.database.transaction() as session:
        await session.execute(text("UPDATE platform_specs SET rate_limit_per_hour = 1 WHERE platform = 'devto'"))
    first = await rig.connect(Platform.DEVTO)
    second = await rig.accounts.connect_with_key(rig.owner, Platform.DEVTO, {"api_key": SECOND_DEVTO_KEY})
    publication_id = await rig.publish([rig.target(Platform.DEVTO, first), rig.target(Platform.DEVTO, second)])
    started = rig.clock.now()

    await rig.pump()

    view = await rig.view(publication_id)
    by_status = {target.status: target for target in view.targets}
    assert set(by_status) == {TargetStatus.PUBLISHED, TargetStatus.PENDING}
    waiting = by_status[TargetStatus.PENDING]
    assert waiting.error_class is ErrorClass.RATE_LIMITED
    assert waiting.last_error_code == "platform_rate_limited"
    assert waiting.next_attempt_at is not None
    assert timedelta(seconds=1) <= waiting.next_attempt_at - started <= timedelta(hours=1)
    assert len(rig.world.devto.articles) == 1
    assert view.status is PublicationStatus.PUBLISHING
