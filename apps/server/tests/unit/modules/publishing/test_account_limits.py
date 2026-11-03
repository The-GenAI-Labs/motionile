import json
from datetime import timedelta
from uuid import uuid4

import pytest
from tests.fakes.publishing import EPOCH, OTHER, USER, PublishingHarness, make_harness

from motionile.core.errors import RateLimitedError
from motionile.modules.publishing import AccountNotConnectedError, AccountNotFoundError, Platform
from motionile.modules.publishing.account_limits import AccountLimitsService, AccountLimitsView, limits_view
from motionile.modules.publishing.exceptions import AccountNeedsReconnectError, PlatformUnavailableError
from motionile.modules.publishing.models import ConnectedAccount
from motionile.modules.publishing.providers import AccountIdentity, JsonValue, ProviderCallError, ProviderLimits, Stage

TIKTOK_DETAILS: dict[str, JsonValue] = {
    "audited": False,
    "creatorPrivacyOptions": ["SELF_ONLY", "PUBLIC_TO_EVERYONE"],
    "creatorUsername": "motion",
    "creatorNickname": "Motion Maker",
    "creatorAvatarUrl": "https://p16.tiktokcdn.com/avatar.jpeg",
    "commentDisabled": True,
    "duetDisabled": False,
    "stitchDisabled": True,
    "maxVideoPostDurationSec": 600,
    "titleMaxUtf16Units": 2200,
}
INSTAGRAM_DETAILS: dict[str, JsonValue] = {"quotaUsage": 7, "quotaTotal": 50, "quotaDurationSeconds": 86_400}


@pytest.fixture
def harness() -> PublishingHarness:
    built = make_harness(platforms=(Platform.YOUTUBE, Platform.TIKTOK, Platform.INSTAGRAM, Platform.DEVTO))
    built.script.identities = [AccountIdentity("channel-1", handle="@motion", display_name="Motion")]
    return built


@pytest.fixture
def limits(harness: PublishingHarness) -> AccountLimitsService:
    return AccountLimitsService(harness.service, harness.states_store, harness.keys, harness.clock)


async def connect(harness: PublishingHarness, platform: Platform) -> ConnectedAccount:
    url = await harness.service.start_oauth(USER, platform, "default")
    state = url.split("state=")[1].split("&")[0]
    outcome = await harness.service.complete_oauth(USER, platform, state, "auth-code")
    assert outcome.result == "connected"
    (account,) = [item for item in harness.world.accounts.values() if item.platform == platform.value]
    return account


async def test_tiktok_limits_carry_the_creator_info_and_no_token(
    harness: PublishingHarness, limits: AccountLimitsService
) -> None:
    account = await connect(harness, Platform.TIKTOK)
    harness.script.limits = ProviderLimits(
        max_duration_ms=600_000,
        max_size_bytes=4_000_000_000,
        privacy_options=("SELF_ONLY",),
        details=TIKTOK_DETAILS,
    )

    view = await limits.read(USER, account.id)

    assert view.platform is Platform.TIKTOK
    assert view.audited is False
    assert view.privacy_options == ["SELF_ONLY"]
    assert view.max_duration_ms == 600_000
    assert view.creator is not None
    assert view.creator.nickname == "Motion Maker"
    assert view.creator.avatar_url == "https://p16.tiktokcdn.com/avatar.jpeg"
    assert view.creator.privacy_level_options == ["SELF_ONLY", "PUBLIC_TO_EVERYONE"]
    assert (view.creator.comment_disabled, view.creator.duet_disabled, view.creator.stitch_disabled) == (
        True,
        False,
        True,
    )
    assert view.creator.max_video_post_duration_sec == 600
    assert view.quota is None
    dumped = json.dumps(view.model_dump(mode="json", by_alias=True))
    assert "fake-access" not in dumped
    assert "client-secret" not in dumped


async def test_an_unsafe_avatar_address_is_dropped(harness: PublishingHarness, limits: AccountLimitsService) -> None:
    account = await connect(harness, Platform.TIKTOK)
    harness.script.limits = ProviderLimits(
        details={**TIKTOK_DETAILS, "creatorAvatarUrl": "http://10.0.0.1/a.png"},
    )

    view = await limits.read(USER, account.id)

    assert view.creator is not None
    assert view.creator.avatar_url is None


async def test_instagram_limits_carry_the_publishing_quota(
    harness: PublishingHarness, limits: AccountLimitsService
) -> None:
    account = await connect(harness, Platform.INSTAGRAM)
    harness.script.limits = ProviderLimits(remaining_posts=43, details=INSTAGRAM_DETAILS)

    view = await limits.read(USER, account.id)

    assert view.remaining_posts == 43
    assert view.quota is not None
    assert (view.quota.usage, view.quota.total, view.quota.duration_seconds) == (7, 50, 86_400)
    assert view.creator is None
    assert view.audited is None


async def test_youtube_limits_say_whether_the_api_client_is_audited(
    harness: PublishingHarness, limits: AccountLimitsService
) -> None:
    account = await connect(harness, Platform.YOUTUBE)
    harness.script.limits = ProviderLimits(privacy_options=("private",))

    view = await limits.read(USER, account.id)

    assert view.audited is False
    assert view.privacy_options == ["private"]
    assert view.creator is None
    assert view.quota is None


@pytest.mark.parametrize("audited", [True, False])
def test_the_audited_flag_follows_the_provider_config_for_youtube_and_tiktok(audited: bool) -> None:
    youtube = limits_view(uuid4(), Platform.YOUTUBE, ProviderLimits(), audited=audited, fetched_at=EPOCH)
    tiktok = limits_view(uuid4(), Platform.TIKTOK, ProviderLimits(), audited=audited, fetched_at=EPOCH)
    instagram = limits_view(uuid4(), Platform.INSTAGRAM, ProviderLimits(), audited=audited, fetched_at=EPOCH)

    assert youtube.audited is audited
    assert tiktok.audited is audited
    assert instagram.audited is None


async def test_a_second_read_within_the_window_is_served_from_the_cache(
    harness: PublishingHarness, limits: AccountLimitsService
) -> None:
    account = await connect(harness, Platform.INSTAGRAM)
    harness.script.limits = ProviderLimits(remaining_posts=43, details=INSTAGRAM_DETAILS)
    harness.script.calls.clear()

    first = await limits.read(USER, account.id)
    harness.script.limits = ProviderLimits(remaining_posts=1, details=INSTAGRAM_DETAILS)
    second = await limits.read(USER, account.id)

    assert harness.script.calls == [Stage.LIMITS]
    assert second == first
    assert second.remaining_posts == 43


async def test_the_cache_entry_lives_between_thirty_and_sixty_seconds(
    harness: PublishingHarness, limits: AccountLimitsService
) -> None:
    account = await connect(harness, Platform.INSTAGRAM)
    harness.states_store.ttls.clear()

    await limits.read(USER, account.id)

    cached = [ttl for key, ttl in harness.states_store.ttls.items() if "publishing.limits" in key]
    assert len(cached) == 1
    assert timedelta(seconds=30) <= cached[0] <= timedelta(seconds=60)


async def test_another_user_gets_not_found_and_never_sees_the_cache(
    harness: PublishingHarness, limits: AccountLimitsService
) -> None:
    account = await connect(harness, Platform.INSTAGRAM)
    await limits.read(USER, account.id)
    harness.script.calls.clear()

    with pytest.raises(AccountNotFoundError):
        await limits.read(OTHER, account.id)

    assert harness.script.calls == []


async def test_a_disconnected_account_has_no_limits_even_when_cached(
    harness: PublishingHarness, limits: AccountLimitsService
) -> None:
    account = await connect(harness, Platform.INSTAGRAM)
    await limits.read(USER, account.id)
    await harness.service.disconnect_account(USER, account.id)

    with pytest.raises(AccountNotConnectedError):
        await limits.read(USER, account.id)


async def test_an_expired_token_is_refreshed_before_the_limits_are_read(
    harness: PublishingHarness, limits: AccountLimitsService
) -> None:
    account = await connect(harness, Platform.TIKTOK)
    harness.clock.advance(timedelta(hours=2))
    harness.script.calls.clear()

    await limits.read(USER, account.id)

    assert harness.script.calls == [Stage.REFRESH, Stage.LIMITS]


async def test_a_corrupt_cache_entry_is_ignored(harness: PublishingHarness, limits: AccountLimitsService) -> None:
    account = await connect(harness, Platform.INSTAGRAM)
    await limits.read(USER, account.id)
    (key,) = [key for key in harness.states_store.values if "publishing.limits" in key]
    harness.states_store.values[key] = b"{not json"
    harness.script.calls.clear()

    view = await limits.read(USER, account.id)

    assert isinstance(view, AccountLimitsView)
    assert harness.script.calls == [Stage.LIMITS]


async def test_an_authorization_failure_flags_the_account_and_asks_for_a_reconnect(
    harness: PublishingHarness, limits: AccountLimitsService
) -> None:
    account = await connect(harness, Platform.TIKTOK)
    harness.script.fail_next(Stage.LIMITS, ProviderCallError("expired", status_code=401))

    with pytest.raises(AccountNeedsReconnectError):
        await limits.read(USER, account.id)

    assert harness.world.accounts[account.id].status == "expired"
    assert [key for key in harness.states_store.values if "limits" in key] == []


async def test_a_rate_limited_platform_answers_with_a_retry_after(
    harness: PublishingHarness, limits: AccountLimitsService
) -> None:
    account = await connect(harness, Platform.TIKTOK)
    harness.script.fail_next(
        Stage.LIMITS, ProviderCallError("slow down", status_code=429, retry_after=timedelta(seconds=30))
    )

    with pytest.raises(RateLimitedError) as raised:
        await limits.read(USER, account.id)

    assert raised.value.code == "platform_rate_limited"
    assert raised.value.headers == {"Retry-After": "30"}


async def test_a_platform_outage_is_a_bad_gateway_and_is_not_cached(
    harness: PublishingHarness, limits: AccountLimitsService
) -> None:
    account = await connect(harness, Platform.TIKTOK)
    harness.script.fail_next(Stage.LIMITS, ProviderCallError("down", status_code=503))

    with pytest.raises(PlatformUnavailableError):
        await limits.read(USER, account.id)

    assert [key for key in harness.states_store.values if "limits" in key] == []
    assert harness.world.accounts[account.id].status == "active"
