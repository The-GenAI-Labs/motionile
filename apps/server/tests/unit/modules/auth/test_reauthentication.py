import base64
import secrets
from collections.abc import Awaitable, Callable
from datetime import timedelta

import pytest
from pydantic import SecretStr
from tests.fakes.auth import CURRENT_VERSIONS, AuthState

from motionile.core.clock import FrozenClock
from motionile.core.errors import ConflictError, RateLimitedError, UnauthorizedError
from motionile.core.security.cookies import SessionCookies
from motionile.core.security.identifiers import normalize_identifier
from motionile.core.security.rbac import Principal
from motionile.core.security.reauthentication import REAUTHENTICATION_MAX_AGE, ReauthenticationRequiredError
from motionile.core.security.tokens import token_hash
from motionile.modules.auth.mfa_service import USER_FAILURE_LIMIT, MfaService
from motionile.modules.auth.oauth.service import OAuthService
from motionile.modules.auth.reauthentication import ReauthenticationService
from motionile.modules.auth.schemas import ReauthenticateRequest, SessionUser
from motionile.modules.auth.service import AuthService
from motionile.modules.auth.totp import PERIOD_SECONDS, code_at, time_step

PASSPHRASE = secrets.token_urlsafe(24)
EMAIL = "reauth@example.com"
STALE = REAUTHENTICATION_MAX_AGE + timedelta(seconds=1)


async def registered(
    service: AuthService, state: AuthState, email: str = EMAIL
) -> tuple[SessionUser, SessionCookies, Principal]:
    ticket, _ = await service.register("Rishabh", normalize_identifier(email), PASSPHRASE, CURRENT_VERSIONS)
    code = state.notifications[-1].code
    assert code is not None
    user, cookies = await service.verify_contact(ticket, code)
    return user, cookies, await service.runtime.tokens.verify(cookies.access)


async def clear_cooldown(service: AuthService, destination: str = EMAIL) -> None:
    store = service.resources.redis_store
    await store.delete(store.keys.key("otp.cooldown", token_hash(destination).hex()))


def by_password(password: str = PASSPHRASE) -> ReauthenticateRequest:
    return ReauthenticateRequest(method="password", password=SecretStr(password))


def secret_of(text: str) -> bytes:
    return base64.b32decode(text + "=" * (-len(text) % 8))


async def enrolled(service: AuthService, clock: FrozenClock, principal: Principal) -> bytes:
    mfa = MfaService(service)
    setup = await mfa.setup(principal)
    secret = secret_of(setup.secret)
    await mfa.confirm(principal, code_at(secret, time_step(clock.now())))
    return secret


def totp_now(secret: bytes, clock: FrozenClock) -> str:
    clock.advance(timedelta(seconds=PERIOD_SECONDS))
    return code_at(secret, time_step(clock.now()))


async def test_a_fresh_sign_in_counts_as_a_recent_authentication(
    auth_service: AuthService, auth_state: AuthState
) -> None:
    _, _, principal = await registered(auth_service, auth_state)

    status = await ReauthenticationService(auth_service).status(principal)

    assert status.methods == ["password", "otp"]
    assert status.otp_destination is not None
    assert EMAIL not in status.otp_destination
    assert status.authenticated_at == auth_service.resources.clock.now()
    assert status.max_age_seconds == 600
    await MfaService(auth_service).setup(principal)


async def test_every_mfa_management_route_needs_a_recent_authentication(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    secret = await enrolled(auth_service, auth_clock, principal)
    mfa = MfaService(auth_service)
    auth_clock.advance(STALE)
    code = totp_now(secret, auth_clock)
    calls: list[Callable[[], Awaitable[object]]] = [
        lambda: mfa.setup(principal),
        lambda: mfa.confirm(principal, code),
        lambda: mfa.regenerate_recovery_codes(principal, code),
        lambda: mfa.disable(principal, "totp", code),
    ]

    for call in calls:
        with pytest.raises(ReauthenticationRequiredError) as error:
            await call()
        assert error.value.code == "reauthentication_required"
        assert error.value.status_code == 403
        assert error.value.extensions == {"maxAgeSeconds": 600}

    await ReauthenticationService(auth_service).confirm(principal, by_password(), None)
    await mfa.disable(principal, "totp", code)
    assert principal.user_id not in auth_state.factors


async def test_sign_out_everywhere_and_revoking_another_session_need_a_recent_authentication(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, other = await registered(auth_service, auth_state)
    await clear_cooldown(auth_service)
    _, cookies = await auth_service.password_login(normalize_identifier(EMAIL), PASSPHRASE)
    principal = await auth_service.runtime.tokens.verify(cookies.access)
    auth_clock.advance(STALE)

    with pytest.raises(ReauthenticationRequiredError):
        await auth_service.logout(principal, everywhere=True)
    with pytest.raises(ReauthenticationRequiredError):
        await auth_service.logout(principal, family_id=other.session_id)
    assert all(row.revoked_at is None for row in auth_state.sessions.values())

    await ReauthenticationService(auth_service).confirm(principal, by_password(), None)
    await auth_service.logout(principal, family_id=other.session_id)
    await auth_service.logout(principal, everywhere=True)
    assert all(row.revoked_at is not None for row in auth_state.sessions.values())


async def test_signing_out_of_the_current_session_never_needs_a_recent_authentication(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    auth_clock.advance(STALE)

    await auth_service.logout(principal)

    assert all(row.revoked_at is not None for row in auth_state.sessions.values())


async def test_linking_and_unlinking_a_sign_in_method_need_a_recent_authentication(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    oauth = OAuthService(auth_service)
    auth_clock.advance(STALE)

    with pytest.raises(ReauthenticationRequiredError):
        await oauth.start("google", "/settings/security", "link", principal)
    with pytest.raises(ReauthenticationRequiredError):
        await oauth.unlink(principal, "google")
    location, _ = await oauth.start("google", "/dashboard", "login", None)
    assert location

    await ReauthenticationService(auth_service).confirm(principal, by_password(), None)
    location, _ = await oauth.start("google", "/settings/security", "link", principal)
    assert location
    await oauth.unlink(principal, "google")


async def test_a_confirmation_expires_after_ten_minutes(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    auth_clock.advance(STALE)
    result = await ReauthenticationService(auth_service).confirm(principal, by_password(), None)
    assert result.expires_at - result.authenticated_at == REAUTHENTICATION_MAX_AGE

    auth_clock.advance(REAUTHENTICATION_MAX_AGE - timedelta(seconds=1))
    await MfaService(auth_service).setup(principal)
    auth_clock.advance(timedelta(seconds=1))

    with pytest.raises(ReauthenticationRequiredError):
        await MfaService(auth_service).setup(principal)
    assert (await ReauthenticationService(auth_service).status(principal)).authenticated_at is None


async def test_a_confirmation_belongs_to_one_session_family(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, first = await registered(auth_service, auth_state)
    await clear_cooldown(auth_service)
    _, cookies = await auth_service.password_login(normalize_identifier(EMAIL), PASSPHRASE)
    second = await auth_service.runtime.tokens.verify(cookies.access)
    auth_clock.advance(STALE)

    await ReauthenticationService(auth_service).confirm(first, by_password(), None)

    await MfaService(auth_service).setup(first)
    with pytest.raises(ReauthenticationRequiredError):
        await MfaService(auth_service).setup(second)


async def test_a_confirmation_survives_a_refresh_of_the_same_family(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, cookies, principal = await registered(auth_service, auth_state)
    auth_clock.advance(STALE)
    await ReauthenticationService(auth_service).confirm(principal, by_password(), None)
    csrf = auth_service.runtime.csrf.issue(principal.session_id) if principal.session_id else ""

    refreshed = await auth_service.refresh(cookies.refresh, csrf, csrf)
    successor = await auth_service.runtime.tokens.verify(refreshed.access)

    assert successor.session_id == principal.session_id
    await MfaService(auth_service).setup(successor)


async def test_a_wrong_password_is_refused_audited_and_records_nothing(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    auth_clock.advance(STALE)

    with pytest.raises(UnauthorizedError) as error:
        await ReauthenticationService(auth_service).confirm(principal, by_password("not-the-passphrase"), None)

    assert error.value.code == "invalid_credentials"
    assert auth_state.audit[-1].action == "auth.reauthentication_failed"
    assert auth_state.audit[-1].metadata == {"method": "password"}
    with pytest.raises(ReauthenticationRequiredError):
        await MfaService(auth_service).setup(principal)


async def test_a_password_is_compared_exactly_as_typed(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    auth_clock.advance(STALE)

    with pytest.raises(UnauthorizedError):
        await ReauthenticationService(auth_service).confirm(principal, by_password(f" {PASSPHRASE} "), None)


async def test_an_authenticator_code_confirms_it_is_the_user_once(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    secret = await enrolled(auth_service, auth_clock, principal)
    auth_clock.advance(STALE)
    code = totp_now(secret, auth_clock)
    service = ReauthenticationService(auth_service)

    assert (await service.status(principal)).methods == ["password", "totp", "otp"]
    await service.confirm(principal, ReauthenticateRequest(method="totp", code=code), None)
    assert auth_state.audit[-1].action == "auth.reauthenticated"
    assert auth_state.audit[-1].metadata == {"method": "totp"}

    with pytest.raises(UnauthorizedError) as error:
        await service.confirm(principal, ReauthenticateRequest(method="totp", code=code), None)
    assert error.value.code == "invalid_mfa_code"


async def test_wrong_authenticator_codes_count_toward_the_mfa_failure_budget(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    secret = await enrolled(auth_service, auth_clock, principal)
    auth_clock.advance(STALE)
    valid = totp_now(secret, auth_clock)
    wrong = "000000" if valid != "000000" else "111111"
    service = ReauthenticationService(auth_service)

    for _ in range(USER_FAILURE_LIMIT):
        with pytest.raises(UnauthorizedError):
            await service.confirm(principal, ReauthenticateRequest(method="totp", code=wrong), None)

    assert principal.user_id is not None
    failures = await auth_service.resources.redis_store.get(MfaService(auth_service).failures_key(principal.user_id))
    assert failures == str(USER_FAILURE_LIMIT).encode()
    with pytest.raises(RateLimitedError) as limited:
        await service.confirm(principal, ReauthenticateRequest(method="totp", code=valid), None)
    assert limited.value.headers["RateLimit-Remaining"] == "0"


async def test_an_authenticator_code_needs_an_enrolled_factor(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    auth_clock.advance(STALE)

    with pytest.raises(ConflictError) as error:
        await ReauthenticationService(auth_service).confirm(
            principal, ReauthenticateRequest(method="totp", code="123456"), None
        )

    assert error.value.code == "mfa_not_enrolled"


async def test_a_code_sent_to_the_primary_contact_confirms_it_is_the_user(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    auth_clock.advance(STALE)
    await clear_cooldown(auth_service)
    service = ReauthenticationService(auth_service)

    ticket, challenge = await service.request_code(principal)

    message = auth_state.notifications[-1]
    assert message.template == "reauthenticate"
    assert message.destination == EMAIL
    assert challenge.destination != EMAIL
    assert message.code is not None
    await service.confirm(principal, ReauthenticateRequest(method="otp", code=message.code), ticket)
    assert auth_state.audit[-1].metadata == {"method": "otp"}
    await MfaService(auth_service).setup(principal)
    with pytest.raises(UnauthorizedError):
        await service.confirm(principal, ReauthenticateRequest(method="otp", code=message.code), ticket)


async def test_another_users_code_never_confirms_this_session(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, victim = await registered(auth_service, auth_state)
    _, _, attacker = await registered(auth_service, auth_state, "attacker@example.com")
    auth_clock.advance(STALE)
    await clear_cooldown(auth_service, "attacker@example.com")
    service = ReauthenticationService(auth_service)
    ticket, _ = await service.request_code(attacker)
    code = auth_state.notifications[-1].code
    assert code is not None

    with pytest.raises(UnauthorizedError) as error:
        await service.confirm(victim, ReauthenticateRequest(method="otp", code=code), ticket)

    assert error.value.code == "invalid_challenge"
    with pytest.raises(ReauthenticationRequiredError):
        await MfaService(auth_service).setup(victim)


async def test_a_login_code_cannot_be_used_to_confirm(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    auth_clock.advance(STALE)
    await clear_cooldown(auth_service)
    ticket, _ = await auth_service.request_otp(normalize_identifier(EMAIL), "login")
    code = auth_state.notifications[-1].code
    assert code is not None

    with pytest.raises(UnauthorizedError):
        await ReauthenticationService(auth_service).confirm(
            principal, ReauthenticateRequest(method="otp", code=code), ticket
        )


async def test_a_revoked_family_loses_its_confirmation(auth_service: AuthService, auth_state: AuthState) -> None:
    _, _, principal = await registered(auth_service, auth_state)
    assert principal.session_id is not None
    recent = auth_service.runtime.recent_authentications

    await auth_service.logout(principal)

    assert await recent.current(principal.session_id) is None
