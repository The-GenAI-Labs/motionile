from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from tests.fakes.publishing import EPOCH, OTHER, USER, InMemoryStateStore

from motionile.core.clock import FrozenClock
from motionile.core.redis import RedisKeyBuilder
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.exceptions import OAuthStateInvalidError
from motionile.modules.publishing.oauth import (
    STATE_TTL,
    OAuthStateService,
    challenge_for,
    is_valid_verifier,
    new_pkce_pair,
    redirect_uri_for,
    result_url,
)

RFC_7636_VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
RFC_7636_CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def make_service() -> tuple[OAuthStateService, InMemoryStateStore]:
    store = InMemoryStateStore()
    return OAuthStateService(store, RedisKeyBuilder("test"), FrozenClock(EPOCH)), store


def test_the_challenge_matches_the_rfc_7636_vector() -> None:
    assert challenge_for(RFC_7636_VERIFIER) == RFC_7636_CHALLENGE


def test_generated_pairs_are_valid_unique_and_unpadded() -> None:
    first = new_pkce_pair()
    second = new_pkce_pair()

    assert first.verifier != second.verifier
    assert is_valid_verifier(first.verifier)
    assert "=" not in first.challenge
    assert challenge_for(first.verifier) == first.challenge
    assert not is_valid_verifier("short")


async def test_a_state_is_stored_hashed_with_a_ten_minute_ttl() -> None:
    service, store = make_service()

    issued = await service.issue(USER, Platform.YOUTUBE, "default", pkce=True)

    assert len(store.values) == 1
    (key,) = store.values
    assert issued.state not in key
    assert store.ttls[key] == STATE_TTL == timedelta(minutes=10)
    assert issued.code_challenge is not None


async def test_a_state_is_single_use() -> None:
    service, _ = make_service()
    issued = await service.issue(USER, Platform.X, "default", pkce=True)

    consumed = await service.consume(issued.state, USER, Platform.X)

    assert consumed.user_id == USER
    assert consumed.platform is Platform.X
    assert consumed.verifier is not None
    assert challenge_for(consumed.verifier) == issued.code_challenge
    with pytest.raises(OAuthStateInvalidError):
        await service.consume(issued.state, USER, Platform.X)


async def test_a_state_without_pkce_carries_no_verifier() -> None:
    service, _ = make_service()
    issued = await service.issue(USER, Platform.FACEBOOK, "default", pkce=False)

    consumed = await service.consume(issued.state, USER, Platform.FACEBOOK)

    assert issued.code_challenge is None
    assert consumed.verifier is None


@pytest.mark.parametrize(
    ("user", "platform"),
    [(OTHER, Platform.YOUTUBE), (USER, Platform.BLOGGER)],
)
async def test_a_state_is_bound_to_its_user_and_platform_and_is_spent_by_a_mismatch(
    user: UUID, platform: Platform
) -> None:
    service, _ = make_service()
    issued = await service.issue(USER, Platform.YOUTUBE, "default", pkce=True)

    with pytest.raises(OAuthStateInvalidError):
        await service.consume(issued.state, user, platform)

    with pytest.raises(OAuthStateInvalidError):
        await service.consume(issued.state, USER, Platform.YOUTUBE)


@pytest.mark.parametrize("state", ["", "unknown", "x" * 500])
async def test_unknown_empty_and_oversized_states_are_rejected(state: str) -> None:
    service, _ = make_service()

    with pytest.raises(OAuthStateInvalidError):
        await service.consume(state, USER, Platform.YOUTUBE)


async def test_the_variant_survives_the_round_trip() -> None:
    service, _ = make_service()
    issued = await service.issue(USER, Platform.LINKEDIN, "pages", pkce=False)

    assert (await service.consume(issued.state, USER, Platform.LINKEDIN)).variant == "pages"


def test_the_redirect_uri_is_built_from_the_base_and_the_platform() -> None:
    assert (
        redirect_uri_for("https://api.motionile.com/", Platform.TIKTOK)
        == "https://api.motionile.com/v1/publishing/oauth/tiktok/callback"
    )


def test_the_result_url_points_at_the_connections_page_with_encoded_parameters() -> None:
    url = result_url("https://motionile.com/", result="failed", code="a b")
    parts = urlsplit(url)

    assert (parts.scheme, parts.netloc, parts.path) == ("https", "motionile.com", "/settings/connections")
    assert parse_qs(parts.query) == {"result": ["failed"], "code": ["a b"]}
