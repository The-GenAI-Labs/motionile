import base64
import secrets
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from tests.fakes.auth import AuthState

from motionile.core.clock import FrozenClock
from motionile.core.ratelimit.policies import DEFAULT_POLICIES, RateLimitScope
from motionile.core.security.cookies import CSRF_COOKIE, TICKET_COOKIE
from motionile.core.security.reauthentication import REAUTHENTICATION_MAX_AGE
from motionile.core.security.tokens import token_hash
from motionile.entrypoints.api import create_app
from motionile.modules.auth.service import AuthService
from motionile.modules.auth.totp import code_at, time_step

CONSENT = {"acceptedTermsVersion": "2026-11-04", "acceptedPrivacyVersion": "2026-11-04"}
EMAIL = "reauth-http@example.com"
PASSWORD = secrets.token_urlsafe(24)
STALE = REAUTHENTICATION_MAX_AGE + timedelta(seconds=1)


@pytest.fixture
async def client(auth_service: AuthService) -> AsyncIterator[AsyncClient]:
    app = create_app(auth_service.resources.settings, resources=auth_service.resources)
    app.state.auth_runtime = auth_service.runtime
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://localhost:8000",
        headers={"Origin": "http://localhost:3000", "X-Turnstile-Token": "test-pass"},
    ) as client:
        yield client


def csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}


async def sign_up(client: AsyncClient, state: AuthState) -> None:
    registered = await client.post(
        "/v1/auth/register", json={"name": "Reauth", "email": EMAIL, "password": PASSWORD, **CONSENT}
    )
    assert registered.status_code == 202, registered.text
    verified = await client.post("/v1/auth/verify", json={"code": state.notifications[-1].code})
    assert verified.status_code == 200, verified.text


async def test_a_stale_session_gets_a_stable_problem_and_succeeds_after_a_password(
    client: AsyncClient, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    await sign_up(client, auth_state)
    auth_clock.advance(STALE)

    refused = await client.post("/v1/auth/mfa/totp/setup", headers=csrf(client))

    assert refused.status_code == 403
    assert refused.headers["content-type"].startswith("application/problem+json")
    body = refused.json()
    assert body["code"] == "reauthentication_required"
    assert body["type"] == "urn:motionile:problem:reauthentication_required"
    assert body["maxAgeSeconds"] == 600
    status = await client.get("/v1/auth/reauthentication")
    assert status.status_code == 200
    assert status.json()["methods"] == ["password", "otp"]
    assert status.json()["authenticatedAt"] is None

    confirmed = await client.post(
        "/v1/auth/reauthentication", headers=csrf(client), json={"method": "password", "password": PASSWORD}
    )

    assert confirmed.status_code == 200, confirmed.text
    assert set(confirmed.json()) == {"authenticatedAt", "expiresAt"}
    retried = await client.post("/v1/auth/mfa/totp/setup", headers=csrf(client))
    assert retried.status_code == 200, retried.text


async def test_sign_out_everywhere_answers_the_problem_until_confirmed(
    client: AsyncClient, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    await sign_up(client, auth_state)
    auth_clock.advance(STALE)

    refused = await client.post("/v1/auth/logout-all", headers=csrf(client))
    assert refused.status_code == 403
    assert refused.json()["code"] == "reauthentication_required"
    confirmed = await client.post(
        "/v1/auth/reauthentication", headers=csrf(client), json={"method": "password", "password": PASSWORD}
    )
    assert confirmed.status_code == 200

    assert (await client.post("/v1/auth/logout-all", headers=csrf(client))).status_code == 204


async def test_a_code_to_the_primary_contact_uses_the_ticket_cookie(
    client: AsyncClient, auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    await sign_up(client, auth_state)
    auth_clock.advance(STALE)
    store = auth_service.resources.redis_store
    await store.delete(store.keys.key("otp.cooldown", token_hash(EMAIL).hex()))

    sent = await client.post("/v1/auth/reauthentication/code", headers=csrf(client))

    assert sent.status_code == 202, sent.text
    assert EMAIL not in sent.text
    assert TICKET_COOKIE in client.cookies
    confirmed = await client.post(
        "/v1/auth/reauthentication",
        headers=csrf(client),
        json={"method": "otp", "code": auth_state.notifications[-1].code},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert TICKET_COOKIE not in client.cookies


async def test_the_confirmation_needs_csrf_and_a_well_formed_proof(client: AsyncClient, auth_state: AuthState) -> None:
    await sign_up(client, auth_state)

    without_csrf = await client.post("/v1/auth/reauthentication", json={"method": "password", "password": PASSWORD})
    mismatched = await client.post(
        "/v1/auth/reauthentication", headers=csrf(client), json={"method": "totp", "password": PASSWORD}
    )
    wrong = await client.post(
        "/v1/auth/reauthentication", headers=csrf(client), json={"method": "password", "password": "wrong-password"}
    )

    assert without_csrf.status_code == 403
    assert mismatched.status_code == 422
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "invalid_credentials"
    assert "wrong-password" not in wrong.text


def test_the_confirmation_is_rate_limited_per_user_and_fails_closed(auth_service: AuthService) -> None:
    schema = create_app(auth_service.resources.settings, resources=auth_service.resources).openapi()
    operations = schema["paths"]["/v1/auth/reauthentication"]
    policy = next(item for item in DEFAULT_POLICIES if item.name == "auth.reauthenticate")

    assert operations["post"]["x-rate-limit-policy"] == "auth.reauthenticate"
    assert operations["get"]["x-rate-limit-policy"] == "api.default"
    assert schema["paths"]["/v1/auth/reauthentication/code"]["post"]["x-rate-limit-policy"] == "auth.otp.send"
    assert policy.fail_closed
    assert {(rule.limit, rule.window_seconds, rule.scope) for rule in policy.rules} == {
        (5, 900, RateLimitScope.USER),
        (20, 86400, RateLimitScope.USER),
    }


async def test_an_enrolled_user_is_asked_for_the_second_factor(
    client: AsyncClient, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    await sign_up(client, auth_state)
    setup = await client.post("/v1/auth/mfa/totp/setup", headers=csrf(client))
    encoded = setup.json()["secret"]
    key = base64.b32decode(encoded + "=" * (-len(encoded) % 8))
    confirmed = await client.post(
        "/v1/auth/mfa/totp/confirm", headers=csrf(client), json={"code": code_at(key, time_step(auth_clock.now()))}
    )
    assert confirmed.status_code == 200, confirmed.text
    auth_clock.advance(STALE)

    status = await client.get("/v1/auth/reauthentication")
    by_password = await client.post(
        "/v1/auth/reauthentication", headers=csrf(client), json={"method": "password", "password": PASSWORD}
    )
    code_request = await client.post("/v1/auth/reauthentication/code", headers=csrf(client))
    by_factor = await client.post(
        "/v1/auth/reauthentication",
        headers=csrf(client),
        json={"method": "totp", "code": code_at(key, time_step(auth_clock.now()))},
    )

    assert status.json()["methods"] == ["totp", "recovery"]
    assert status.json()["otpDestination"] is None
    assert by_password.status_code == 403
    assert by_password.json()["code"] == "reauthentication_factor_required"
    assert by_password.json()["methods"] == "totp,recovery"
    assert code_request.status_code == 403
    assert code_request.json()["code"] == "reauthentication_factor_required"
    assert by_factor.status_code == 200, by_factor.text
