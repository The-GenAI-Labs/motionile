import base64
import secrets
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient, Response
from tests.fakes.auth import AuthState

from motionile.core.clock import FrozenClock
from motionile.core.security.cookies import ACCESS_COOKIE, CSRF_COOKIE, MFA_COOKIE, TICKET_COOKIE
from motionile.core.security.identifiers import normalize_identifier
from motionile.core.security.tokens import token_hash
from motionile.entrypoints.api import create_app
from motionile.modules.auth.events import ContactVerified
from motionile.modules.auth.mfa_service import USER_FAILURE_LIMIT
from motionile.modules.auth.service import AuthService
from motionile.modules.auth.totp import PERIOD_SECONDS, code_at, time_step

CONSENT = {"acceptedTermsVersion": "2026-11-04", "acceptedPrivacyVersion": "2026-11-04"}
EMAIL = "mfa-http@example.com"
PASSWORD = secrets.token_urlsafe(24)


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


def decoded(secret: str) -> bytes:
    return base64.b32decode(secret + "=" * (-len(secret) % 8))


def advance(clock: FrozenClock) -> None:
    clock.advance(timedelta(seconds=PERIOD_SECONDS))


def current_code(secret: bytes, clock: FrozenClock) -> str:
    return code_at(secret, time_step(clock.now()))


async def sign_up(client: AsyncClient, state: AuthState) -> None:
    registered = await client.post(
        "/v1/auth/register", json={"name": "MFA", "email": EMAIL, "password": PASSWORD, **CONSENT}
    )
    assert registered.status_code == 202, registered.text
    verified = await client.post("/v1/auth/verify", json={"code": state.notifications[-1].code})
    assert verified.status_code == 200, verified.text


async def enrol(client: AsyncClient, clock: FrozenClock) -> tuple[bytes, list[str]]:
    setup = await client.post("/v1/auth/mfa/totp/setup", headers=csrf(client))
    assert setup.status_code == 200, setup.text
    assert set(setup.json()) == {"secret", "otpauthUri"}
    secret = decoded(setup.json()["secret"])
    confirmed = await client.post(
        "/v1/auth/mfa/totp/confirm", headers=csrf(client), json={"code": current_code(secret, clock)}
    )
    assert confirmed.status_code == 200, confirmed.text
    return secret, confirmed.json()["recoveryCodes"]


async def sign_out(client: AsyncClient) -> None:
    assert (await client.post("/v1/auth/logout", headers=csrf(client))).status_code == 204
    client.cookies.clear()


def assert_mfa_challenge(response: Response) -> None:
    assert response.status_code == 403, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["code"] == "mfa_required"
    assert body["type"] == "urn:motionile:problem:mfa_required"
    assert body["mfa"] == {"methods": ["totp", "recovery"], "expiresIn": 300}
    cookie = next(value for value in response.headers.get_list("set-cookie") if value.startswith(MFA_COOKIE + "="))
    lowered = cookie.lower()
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=strict" in lowered
    assert "path=/v1/auth" in lowered
    assert "max-age=300" in lowered
    assert not any(value.startswith(ACCESS_COOKIE + "=") for value in response.headers.get_list("set-cookie"))


async def test_password_sign_in_of_an_enrolled_user_needs_the_second_factor(
    client: AsyncClient, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    await sign_up(client, auth_state)
    secret, _ = await enrol(client, auth_clock)
    status = await client.get("/v1/auth/mfa")
    assert status.status_code == 200
    assert status.json()["enrolled"] is True
    assert status.json()["recoveryCodesRemaining"] == 10
    assert status.json()["required"] is False
    await sign_out(client)

    login = await client.post("/v1/auth/login", json={"identifier": EMAIL, "password": PASSWORD})

    assert_mfa_challenge(login)
    assert (await client.get("/v1/auth/me")).status_code == 401
    advance(auth_clock)
    valid = current_code(secret, auth_clock)
    wrong = await client.post("/v1/auth/mfa/verify", json={"code": "000000" if valid != "000000" else "111111"})
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "invalid_mfa_code"
    verified = await client.post("/v1/auth/mfa/verify", json={"code": valid, "method": "totp"})
    assert verified.status_code == 200, verified.text
    assert any(value.startswith(MFA_COOKIE + '=""') for value in verified.headers.get_list("set-cookie"))
    assert (await client.get("/v1/auth/me")).status_code == 200


async def test_verify_without_the_ticket_cookie_is_refused(client: AsyncClient) -> None:
    response = await client.post("/v1/auth/mfa/verify", json={"code": "123456"})

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_challenge"


async def test_verify_refuses_extra_fields_and_malformed_codes(client: AsyncClient) -> None:
    extra = await client.post("/v1/auth/mfa/verify", json={"code": "123456", "userId": "x"})
    malformed = await client.post("/v1/auth/mfa/verify", json={"code": "12<>56"})
    method = await client.post("/v1/auth/mfa/verify", json={"code": "123456", "method": "sms"})

    assert [extra.status_code, malformed.status_code, method.status_code] == [422, 422, 422]


async def test_the_per_user_lockout_answers_a_problem_with_rate_limit_headers(
    client: AsyncClient, auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    await sign_up(client, auth_state)
    await enrol(client, auth_clock)
    user_id = next(iter(auth_state.users))
    await sign_out(client)
    store = auth_service.resources.redis_store
    await store.set(store.keys.key("auth.mfa_failures", user_id), str(USER_FAILURE_LIMIT), ttl=timedelta(seconds=900))
    assert_mfa_challenge(await client.post("/v1/auth/login", json={"identifier": EMAIL, "password": PASSWORD}))

    response = await client.post("/v1/auth/mfa/verify", json={"code": "123456"})

    assert response.status_code == 429, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "rate_limited"
    assert response.headers["ratelimit-limit"] == str(USER_FAILURE_LIMIT)
    assert response.headers["ratelimit-remaining"] == "0"
    assert 890 <= int(response.headers["ratelimit-reset"]) <= 900
    assert response.headers["retry-after"] == response.headers["ratelimit-reset"]


async def test_management_routes_require_the_csrf_token(client: AsyncClient, auth_state: AuthState) -> None:
    await sign_up(client, auth_state)

    response = await client.post("/v1/auth/mfa/totp/setup")

    assert response.status_code == 403
    assert response.json()["code"] == "csrf_failed"


async def test_contact_verification_commits_before_the_mfa_challenge(
    client: AsyncClient, auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    verified: list[ContactVerified] = []

    async def capture(event: ContactVerified) -> None:
        verified.append(event)

    auth_service.resources.events.subscribe(ContactVerified, capture, name="test.mfa.contact_verified")
    await sign_up(client, auth_state)
    await enrol(client, auth_clock)
    user_id = next(iter(auth_state.users))
    await sign_out(client)
    store = auth_service.resources.redis_store
    await store.delete(store.keys.key("otp.cooldown", token_hash(EMAIL).hex()))
    ticket, _, code = await auth_service.runtime.otp.issue("verify_contact", normalize_identifier(EMAIL), user_id)
    before = len(verified)

    response = await client.post(
        "/v1/auth/verify", json={"code": code}, headers={"Cookie": f"{TICKET_COOKIE}={ticket}"}
    )

    assert_mfa_challenge(response)
    assert len(verified) == before + 1
    assert any(event.action == "auth.mfa.challenged" for event in auth_state.audit)


async def test_oauth_sign_in_of_an_enrolled_user_redirects_to_the_challenge(
    client: AsyncClient, auth_clock: FrozenClock
) -> None:
    start = await client.get("/v1/auth/oauth/google/start")
    provider = await client.get(start.headers["location"])
    first = await client.get(provider.headers["location"])
    assert first.headers["location"] == "http://localhost:3000/dashboard"
    secret, _ = await enrol(client, auth_clock)
    await sign_out(client)

    start = await client.get("/v1/auth/oauth/google/start")
    provider = await client.get(start.headers["location"])
    callback = await client.get(provider.headers["location"])

    assert callback.status_code == 302
    assert callback.headers["location"] == "http://localhost:3000/login/mfa?next=%2Fdashboard"
    cookies = callback.headers.get_list("set-cookie")
    assert any(value.startswith(MFA_COOKIE + "=") for value in cookies)
    assert not any(value.startswith(ACCESS_COOKIE + "=") for value in cookies)
    assert (await client.get("/v1/auth/me")).status_code == 401
    advance(auth_clock)
    verified = await client.post("/v1/auth/mfa/verify", json={"code": current_code(secret, auth_clock)})
    assert verified.status_code == 200, verified.text
    assert (await client.get("/v1/auth/me")).status_code == 200


async def test_mfa_secrets_and_codes_never_reach_logs_or_audits(
    client: AsyncClient, auth_state: AuthState, auth_clock: FrozenClock, capfd: pytest.CaptureFixture[str]
) -> None:
    await sign_up(client, auth_state)
    setup = await client.post("/v1/auth/mfa/totp/setup", headers=csrf(client))
    secret_text = setup.json()["secret"]
    secret = decoded(secret_text)
    first_code = current_code(secret, auth_clock)
    confirmed = await client.post("/v1/auth/mfa/totp/confirm", headers=csrf(client), json={"code": first_code})
    recovery = confirmed.json()["recoveryCodes"]
    await sign_out(client)
    login = await client.post("/v1/auth/login", json={"identifier": EMAIL, "password": PASSWORD})
    ticket = login.cookies.get(MFA_COOKIE) or ""
    verified = await client.post("/v1/auth/mfa/verify", json={"code": recovery[0], "method": "recovery"})
    assert verified.status_code == 200, verified.text

    captured = capfd.readouterr()
    output = (
        captured.out
        + captured.err
        + "".join(event.model_dump_json() for event in auth_state.audit)
        + "".join(message.model_dump_json() for message in auth_state.notifications)
    )
    for value in (secret_text, first_code, ticket, *recovery):
        assert value
        assert value not in output
