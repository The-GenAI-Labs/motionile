from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute
from pydantic import ValidationError

from motionile.core.ids import new_id
from motionile.modules.users import UserPreference
from motionile.modules.users.exceptions import WelcomeEntryInvalidError
from motionile.modules.users.router import users_router
from motionile.modules.users.schemas import OnboardingResponse, OnboardingUpdateRequest
from motionile.modules.users.service import onboarding_of, require_newer_banner_grant
from motionile.modules.users.welcome import BANNER_GRANT_WINDOW, BannerGrant

NOW = datetime(2026, 11, 15, 9, 30, tzinfo=UTC)


def test_a_user_without_preferences_has_not_started_the_tour() -> None:
    assert onboarding_of(None) == OnboardingResponse(
        tour_started=False, tour_dismissed=False, welcome_dismissed_for=None
    )


def test_the_tour_state_is_read_from_the_preference_timestamps() -> None:
    entry = uuid4()
    row = UserPreference(user_id=uuid4(), tour_started_at=NOW, tour_dismissed_at=None, welcome_dismissed_entry_id=entry)

    state = onboarding_of(row)

    assert (state.tour_started, state.tour_dismissed, state.welcome_dismissed_for) == (True, False, entry)
    assert state.model_dump(by_alias=True) == {
        "tourStarted": True,
        "tourDismissed": False,
        "welcomeDismissedFor": entry,
    }


def test_an_update_needs_at_least_one_field() -> None:
    with pytest.raises(ValidationError):
        OnboardingUpdateRequest.model_validate({})


@pytest.mark.parametrize(
    "body",
    [
        {"tourStarted": False},
        {"tourDismissed": False},
        {"welcomeDismissedFor": "not-a-uuid"},
        {"tourStarted": True, "unknown": 1},
        {"tourStarted": "yes"},
    ],
)
def test_the_tour_can_only_move_forward_and_unknown_fields_are_refused(body: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        OnboardingUpdateRequest.model_validate(body)


def test_a_migrated_browser_state_is_accepted_in_camel_case() -> None:
    entry = uuid4()

    request = OnboardingUpdateRequest.model_validate(
        {"tourStarted": True, "tourDismissed": True, "welcomeDismissedFor": str(entry)}
    )

    assert (request.tour_started, request.tour_dismissed, request.welcome_dismissed_for) == (True, True, entry)


def test_the_onboarding_routes_live_under_the_preferences() -> None:
    found = {
        (method, route.path, route.operation_id or route.name)
        for route in users_router.routes
        if isinstance(route, APIRoute) and route.path.endswith("/onboarding")
        for method in route.methods or ()
    }

    assert found == {
        ("GET", "/users/me/preferences/onboarding", "get_onboarding"),
        ("PATCH", "/users/me/preferences/onboarding", "update_onboarding"),
    }


def banner(age: timedelta) -> BannerGrant:
    return BannerGrant(new_id(), NOW - age)


OLDEST = NOW - BANNER_GRANT_WINDOW


def test_a_recent_promotional_grant_can_be_dismissed_when_nothing_is_stored() -> None:
    require_newer_banner_grant(banner(timedelta(days=2)), None, OLDEST)


def test_a_newer_grant_replaces_an_older_one_and_an_older_one_is_refused() -> None:
    older, newer = banner(timedelta(days=5)), banner(timedelta(days=1))

    require_newer_banner_grant(newer, older, OLDEST)
    with pytest.raises(WelcomeEntryInvalidError) as raised:
        require_newer_banner_grant(older, newer, OLDEST)

    assert raised.value.code == "welcome_entry_invalid"
    assert int(raised.value.status_code) == 422


def test_grants_created_in_the_same_instant_are_ordered_by_their_identifier() -> None:
    first = BannerGrant(new_id(), NOW)
    second = BannerGrant(new_id(), NOW)

    require_newer_banner_grant(second, first, OLDEST)
    with pytest.raises(WelcomeEntryInvalidError):
        require_newer_banner_grant(first, second, OLDEST)


def test_an_unknown_foreign_or_stale_entry_is_refused() -> None:
    with pytest.raises(WelcomeEntryInvalidError):
        require_newer_banner_grant(None, None, OLDEST)
    with pytest.raises(WelcomeEntryInvalidError):
        require_newer_banner_grant(banner(BANNER_GRANT_WINDOW + timedelta(minutes=1)), None, OLDEST)
