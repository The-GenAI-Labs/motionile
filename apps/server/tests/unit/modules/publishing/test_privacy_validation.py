from uuid import uuid4

import pytest
from tests.fakes.publishing import make_spec

from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.models import PublicationTarget
from motionile.modules.publishing.providers import ProviderLimits
from motionile.modules.publishing.providers.tiktok import PRIVACY_LEVELS
from motionile.modules.publishing.providers.youtube import PRIVACY_VALUES
from motionile.modules.publishing.validation import LiveLimits, check_settings

TIKTOK_CREATOR_OPTIONS = ("PUBLIC_TO_EVERYONE", "SELF_ONLY")


def target_with(platform: Platform, settings: dict[str, object]) -> PublicationTarget:
    return PublicationTarget(id=uuid4(), platform=platform.value, settings=settings, hashtags=[])


def tiktok_limits(*, audited: bool) -> LiveLimits:
    return LiveLimits(
        ProviderLimits(
            privacy_options=TIKTOK_CREATOR_OPTIONS if audited else ("SELF_ONLY",),
            details={"audited": audited, "creatorPrivacyOptions": list(TIKTOK_CREATOR_OPTIONS)},
        )
    )


def youtube_limits(*, audited: bool) -> LiveLimits:
    return LiveLimits(
        ProviderLimits(
            privacy_options=PRIVACY_VALUES if audited else ("private",),
            details={"audited": audited, "declaredPrivacyOptions": list(PRIVACY_VALUES)},
        )
    )


def codes_of(platform: Platform, settings: dict[str, object], live: LiveLimits) -> dict[str, str]:
    issues = check_settings(target_with(platform, settings), make_spec(platform), live)
    return {issue.code: issue.severity for issue in issues}


def test_the_tiktok_privacy_level_key_is_checked_against_the_live_options() -> None:
    codes = codes_of(Platform.TIKTOK, {"privacy_level": "FOLLOWER_OF_CREATOR"}, tiktok_limits(audited=True))

    assert codes == {"privacy_not_allowed": "error"}


def test_a_tiktok_privacy_level_the_creator_offers_is_accepted_once_audited() -> None:
    assert codes_of(Platform.TIKTOK, {"privacy_level": "PUBLIC_TO_EVERYONE"}, tiktok_limits(audited=True)) == {}
    assert set(PRIVACY_LEVELS) >= {"PUBLIC_TO_EVERYONE", "SELF_ONLY"}


def test_an_unaudited_tiktok_client_reports_the_private_only_rule_as_a_warning() -> None:
    codes = codes_of(Platform.TIKTOK, {"privacy_level": "PUBLIC_TO_EVERYONE"}, tiktok_limits(audited=False))

    assert codes == {"privacy_limited_until_audit": "warning"}


def test_an_unaudited_tiktok_client_still_rejects_a_level_the_creator_does_not_offer() -> None:
    codes = codes_of(Platform.TIKTOK, {"privacy_level": "MUTUAL_FOLLOW_FRIENDS"}, tiktok_limits(audited=False))

    assert codes == {"privacy_not_allowed": "error"}


def test_an_unaudited_youtube_project_reports_the_private_only_rule() -> None:
    codes = codes_of(Platform.YOUTUBE, {"privacy_status": "public"}, youtube_limits(audited=False))

    assert codes == {"privacy_limited_until_audit": "warning"}


def test_private_is_always_fine_on_an_unaudited_youtube_project() -> None:
    assert codes_of(Platform.YOUTUBE, {"privacy_status": "private"}, youtube_limits(audited=False)) == {}


def test_an_unknown_youtube_privacy_status_is_an_error() -> None:
    codes = codes_of(Platform.YOUTUBE, {"privacy_status": "friends"}, youtube_limits(audited=True))

    assert codes == {"privacy_not_allowed": "error"}


@pytest.mark.parametrize("name", ["privacy", "privacyLevel"])
def test_the_old_setting_names_are_not_privacy_settings(name: str) -> None:
    assert codes_of(Platform.TIKTOK, {name: "anything"}, tiktok_limits(audited=True)) == {}


def test_without_live_limits_no_privacy_issue_is_raised() -> None:
    assert codes_of(Platform.TIKTOK, {"privacy_level": "SELF_ONLY"}, LiveLimits()) == {}
    assert codes_of(Platform.TIKTOK, {"privacy_level": "SELF_ONLY"}, LiveLimits(unavailable=True)) == {}


def test_a_provider_without_declared_options_falls_back_to_the_effective_ones() -> None:
    live = LiveLimits(ProviderLimits(privacy_options=("public", "private")))

    assert codes_of(Platform.YOUTUBE, {"privacy_status": "friends"}, live) == {"privacy_not_allowed": "error"}
    assert codes_of(Platform.YOUTUBE, {"privacy_status": "public"}, live) == {}
