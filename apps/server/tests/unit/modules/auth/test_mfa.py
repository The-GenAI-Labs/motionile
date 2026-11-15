import base64
import secrets
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

import pytest
from tests.fakes.auth import CURRENT_VERSIONS, AuthState

from motionile.core.clock import FrozenClock
from motionile.core.errors import ConflictError, RateLimitedError, UnauthorizedError
from motionile.core.security.cookies import SessionCookies
from motionile.core.security.identifiers import normalize_identifier
from motionile.core.security.rbac import Principal, PrincipalKind
from motionile.core.security.tokens import token_hash
from motionile.modules.auth.exceptions import MfaRequiredError
from motionile.modules.auth.mfa_service import USER_FAILURE_LIMIT, MfaService
from motionile.modules.auth.mfa_tickets import MAX_TICKET_ATTEMPTS
from motionile.modules.auth.schemas import SessionUser
from motionile.modules.auth.service import AuthService
from motionile.modules.auth.totp import PERIOD_SECONDS, code_at, time_step

PASSPHRASE = secrets.token_urlsafe(24)
REPLACEMENT = "Motionile-replacement-passphrase-2026"
EMAIL = "mfa@example.com"


@dataclass(frozen=True)
class Enrolment:
    user: SessionUser
    cookies: SessionCookies
    secret: bytes
    secret_text: str
    recovery_codes: list[str]


async def clear_cooldown(service: AuthService, destination: str = EMAIL) -> None:
    store = service.resources.redis_store
    await store.delete(store.keys.key("otp.cooldown", token_hash(destination).hex()))


async def principal_of(service: AuthService, cookies: SessionCookies) -> Principal:
    return await service.runtime.tokens.verify(cookies.access)


async def registered(service: AuthService, state: AuthState, email: str = EMAIL) -> tuple[SessionUser, SessionCookies]:
    ticket, _ = await service.register("Rishabh", normalize_identifier(email), PASSPHRASE, CURRENT_VERSIONS)
    code = state.notifications[-1].code
    assert code is not None
    return await service.verify_contact(ticket, code)


def current_code(secret: bytes, clock: FrozenClock) -> str:
    return code_at(secret, time_step(clock.now()))


def next_step(clock: FrozenClock) -> None:
    clock.advance(timedelta(seconds=PERIOD_SECONDS))


async def enrol(service: AuthService, state: AuthState, clock: FrozenClock, email: str = EMAIL) -> Enrolment:
    user, cookies = await registered(service, state, email)
    mfa = MfaService(service)
    identity = await principal_of(service, cookies)
    setup = await mfa.setup(identity)
    secret = base64.b32decode(setup.secret + "=" * (-len(setup.secret) % 8))
    codes, access = await mfa.confirm(identity, current_code(secret, clock))
    assert (await service.runtime.tokens.verify(access.access)).mfa
    return Enrolment(user, cookies, secret, setup.secret, codes.recovery_codes)


async def challenged(service: AuthService) -> str:
    with pytest.raises(MfaRequiredError) as error:
        await service.password_login(normalize_identifier(EMAIL), PASSPHRASE)
    return error.value.ticket


async def test_an_enrolled_user_cannot_sign_in_again_without_a_second_factor(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    await auth_service.logout(await principal_of(auth_service, enrolment.cookies))
    sessions_before = len(auth_state.sessions)

    ticket = await challenged(auth_service)

    assert len(auth_state.sessions) == sessions_before
    next_step(auth_clock)
    user, cookies = await MfaService(auth_service).verify_challenge(
        ticket, "totp", current_code(enrolment.secret, auth_clock)
    )
    identity = await principal_of(auth_service, cookies)
    assert user.id == enrolment.user.id
    assert identity.mfa
    assert auth_state.sessions[identity.session_id or UUID(int=0)].mfa_verified_at == auth_clock.now()
    assert any(event.action == "auth.mfa.verified" for event in auth_state.audit)


async def test_a_replayed_totp_is_refused(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    next_step(auth_clock)
    code = current_code(enrolment.secret, auth_clock)
    mfa = MfaService(auth_service)
    await mfa.verify_challenge(await challenged(auth_service), "totp", code)

    with pytest.raises(UnauthorizedError) as error:
        await mfa.verify_challenge(await challenged(auth_service), "totp", code)

    assert error.value.code == "invalid_mfa_code"


async def test_the_confirmation_code_cannot_be_replayed_at_sign_in(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)

    with pytest.raises(UnauthorizedError) as error:
        await MfaService(auth_service).verify_challenge(
            await challenged(auth_service), "totp", current_code(enrolment.secret, auth_clock)
        )

    assert error.value.code == "invalid_mfa_code"


async def test_a_recovery_code_works_once_and_notifies_the_user(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    mfa = MfaService(auth_service)
    code = enrolment.recovery_codes[0].upper()

    user, _ = await mfa.verify_challenge(await challenged(auth_service), "recovery", code)

    assert user.id == enrolment.user.id
    assert auth_state.notifications[-1].template == "mfa_recovery_used"
    assert any(event.action == "auth.mfa.recovery_used" for event in auth_state.audit)
    with pytest.raises(UnauthorizedError) as error:
        await mfa.verify_challenge(await challenged(auth_service), "recovery", code)
    assert error.value.code == "invalid_mfa_code"
    status = await mfa.status(await principal_of(auth_service, enrolment.cookies))
    assert status.recovery_codes_remaining == 9


async def test_recovery_codes_are_stored_only_as_argon2id_hashes(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)

    stored = [row.code_hash for row in auth_state.recovery_codes]
    assert len(stored) == 10
    assert all(value.startswith("$argon2id$") for value in stored)
    assert not set(enrolment.recovery_codes) & set(stored)
    factor = auth_state.factors[enrolment.user.id]
    assert enrolment.secret not in factor.secret_ciphertext
    assert factor.key_version == 1


async def test_otp_sign_in_stops_at_the_challenge(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    await enrol(auth_service, auth_state, auth_clock)
    await clear_cooldown(auth_service)
    ticket, _ = await auth_service.request_otp(normalize_identifier(EMAIL), "login")
    code = auth_state.notifications[-1].code
    assert code is not None

    with pytest.raises(MfaRequiredError):
        await auth_service.otp_login(ticket, code)


async def test_contact_verification_stops_at_the_challenge(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    await clear_cooldown(auth_service)
    identifier = normalize_identifier(EMAIL)
    ticket, _, code = await auth_service.runtime.otp.issue("verify_contact", identifier, enrolment.user.id)

    with pytest.raises(MfaRequiredError):
        await auth_service.verify_contact(ticket, code)

    assert auth_state.users[enrolment.user.id].status == "active"


async def test_a_password_reset_keeps_the_factor_and_the_next_login_asks_for_it(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    await clear_cooldown(auth_service)
    ticket, _ = await auth_service.request_otp(normalize_identifier(EMAIL), "password_reset")
    code = auth_state.notifications[-1].code
    assert code is not None

    await auth_service.reset_password(ticket, code, REPLACEMENT)

    assert auth_state.factors[enrolment.user.id].confirmed_at is not None
    assert len(auth_state.recovery_codes) == 10
    with pytest.raises(MfaRequiredError):
        await auth_service.password_login(normalize_identifier(EMAIL), REPLACEMENT)


async def test_wrong_codes_burn_the_ticket_after_five_attempts(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    next_step(auth_clock)
    valid = current_code(enrolment.secret, auth_clock)
    wrong = "000000" if valid != "000000" else "111111"
    ticket = await challenged(auth_service)
    mfa = MfaService(auth_service)
    codes: list[str] = []
    for _ in range(MAX_TICKET_ATTEMPTS):
        with pytest.raises(UnauthorizedError) as error:
            await mfa.verify_challenge(ticket, "totp", wrong)
        codes.append(error.value.code)

    assert codes == ["invalid_mfa_code"] * (MAX_TICKET_ATTEMPTS - 1) + ["invalid_challenge"]
    with pytest.raises(UnauthorizedError) as burned:
        await mfa.verify_challenge(ticket, "totp", valid)
    assert burned.value.code == "invalid_challenge"


async def test_a_ticket_is_single_use(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    next_step(auth_clock)
    ticket = await challenged(auth_service)
    mfa = MfaService(auth_service)
    await mfa.verify_challenge(ticket, "totp", current_code(enrolment.secret, auth_clock))
    next_step(auth_clock)

    with pytest.raises(UnauthorizedError) as error:
        await mfa.verify_challenge(ticket, "totp", current_code(enrolment.secret, auth_clock))

    assert error.value.code == "invalid_challenge"


async def test_tickets_expire_after_five_minutes(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    await enrol(auth_service, auth_state, auth_clock)
    ticket = await challenged(auth_service)
    store = auth_service.resources.redis_store

    ttl = await store.client.pttl(auth_service.runtime.mfa_tickets.ticket_key(ticket))

    assert 0 < ttl <= 300_000


async def test_repeated_failures_for_one_user_are_rate_limited_across_tickets(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    next_step(auth_clock)
    valid = current_code(enrolment.secret, auth_clock)
    wrong = "000000" if valid != "000000" else "111111"
    mfa = MfaService(auth_service)
    for _ in range(USER_FAILURE_LIMIT):
        with pytest.raises(UnauthorizedError):
            await mfa.verify_challenge(await challenged(auth_service), "totp", wrong)

    with pytest.raises(RateLimitedError):
        await mfa.verify_challenge(await challenged(auth_service), "totp", valid)


async def test_confirming_revokes_other_sessions_and_notifies(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    user, current = await registered(auth_service, auth_state)
    _, other = await auth_service.password_login(normalize_identifier(EMAIL), PASSPHRASE)
    mfa = MfaService(auth_service)
    identity = await principal_of(auth_service, current)
    setup = await mfa.setup(identity)
    secret = base64.b32decode(setup.secret + "=" * (-len(setup.secret) % 8))

    _, access = await mfa.confirm(identity, current_code(secret, auth_clock))

    await principal_of(auth_service, current)
    with pytest.raises(UnauthorizedError):
        await principal_of(auth_service, other)
    current_row = auth_state.sessions[identity.session_id or UUID(int=0)]
    assert current_row.mfa_verified_at == auth_clock.now()
    assert (await auth_service.runtime.tokens.verify(access.access)).session_id == identity.session_id
    assert auth_state.notifications[-1].template == "mfa_enabled"
    refreshed = await auth_service.refresh(current.refresh, current.csrf, current.csrf)
    assert (await principal_of(auth_service, refreshed)).mfa
    assert (await mfa.status(identity)).enrolled
    assert user.id in auth_state.factors


async def test_a_wrong_confirmation_code_leaves_the_factor_pending(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    user, cookies = await registered(auth_service, auth_state)
    mfa = MfaService(auth_service)
    identity = await principal_of(auth_service, cookies)
    setup = await mfa.setup(identity)
    secret = base64.b32decode(setup.secret + "=" * (-len(setup.secret) % 8))
    valid = current_code(secret, auth_clock)

    with pytest.raises(UnauthorizedError) as error:
        await mfa.confirm(identity, "000000" if valid != "000000" else "111111")

    assert error.value.code == "invalid_mfa_code"
    assert auth_state.factors[user.id].confirmed_at is None
    assert auth_state.recovery_codes == []
    _, again = await auth_service.password_login(normalize_identifier(EMAIL), PASSPHRASE)
    assert again.access


async def test_setup_replaces_a_pending_factor_and_refuses_an_enrolled_one(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    user, cookies = await registered(auth_service, auth_state)
    mfa = MfaService(auth_service)
    identity = await principal_of(auth_service, cookies)
    first = await mfa.setup(identity)
    second = await mfa.setup(identity)
    assert first.secret != second.secret
    secret = base64.b32decode(second.secret + "=" * (-len(second.secret) % 8))
    await mfa.confirm(identity, current_code(secret, auth_clock))

    with pytest.raises(ConflictError) as error:
        await mfa.setup(identity)

    assert error.value.code == "mfa_already_enrolled"
    assert second.otpauth_uri.startswith("otpauth://totp/Motionile:")
    assert user.id in auth_state.factors


async def test_recovery_codes_can_be_regenerated_with_a_current_code(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    next_step(auth_clock)
    mfa = MfaService(auth_service)
    identity = await principal_of(auth_service, enrolment.cookies)

    fresh = await mfa.regenerate_recovery_codes(identity, current_code(enrolment.secret, auth_clock))

    assert not set(fresh.recovery_codes) & set(enrolment.recovery_codes)
    with pytest.raises(UnauthorizedError):
        await mfa.verify_challenge(await challenged(auth_service), "recovery", enrolment.recovery_codes[0])
    await mfa.verify_challenge(await challenged(auth_service), "recovery", fresh.recovery_codes[0])


async def test_a_user_without_an_admin_role_can_turn_mfa_off(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    next_step(auth_clock)
    identity = await principal_of(auth_service, enrolment.cookies)

    await MfaService(auth_service).disable(identity, "totp", current_code(enrolment.secret, auth_clock))

    assert enrolment.user.id not in auth_state.factors
    assert auth_state.recovery_codes == []
    assert all(row.mfa_verified_at is None for row in auth_state.sessions.values())
    assert auth_state.notifications[-1].template == "mfa_disabled"
    _, cookies = await auth_service.password_login(normalize_identifier(EMAIL), PASSPHRASE)
    assert not (await principal_of(auth_service, cookies)).mfa


async def test_an_admin_role_holder_cannot_turn_mfa_off(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    auth_state.roles[enrolment.user.id] = ["user", "admin"]
    next_step(auth_clock)
    mfa = MfaService(auth_service)
    identity = await principal_of(auth_service, enrolment.cookies)

    with pytest.raises(ConflictError) as error:
        await mfa.disable(identity, "totp", current_code(enrolment.secret, auth_clock))

    assert error.value.code == "mfa_required_by_role"
    assert enrolment.user.id in auth_state.factors
    status = await mfa.status(identity)
    assert status.required
    assert status.enrolled


async def test_an_admin_can_turn_mfa_off_when_the_rule_is_switched_off(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    auth_state.roles[enrolment.user.id] = ["user", "admin"]
    auth_state.admin_mfa_required = False
    next_step(auth_clock)
    mfa = MfaService(auth_service)
    identity = await principal_of(auth_service, enrolment.cookies)

    assert not (await mfa.status(identity)).required
    await mfa.disable(identity, "recovery", enrolment.recovery_codes[1])

    assert enrolment.user.id not in auth_state.factors


async def test_an_admin_reset_removes_the_factor_signs_out_and_is_audited(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    actor = Principal(kind=PrincipalKind.USER, user_id=UUID(int=99), session_id=UUID(int=98), mfa=True)

    await MfaService(auth_service).admin_reset(actor, enrolment.user.id, "Lost their phone; identity checked")

    assert enrolment.user.id not in auth_state.factors
    assert auth_state.recovery_codes == []
    with pytest.raises(UnauthorizedError):
        await principal_of(auth_service, enrolment.cookies)
    reset = next(event for event in auth_state.audit if event.action == "auth.mfa.reset")
    assert reset.actor_user_id == actor.user_id
    assert reset.target_id == str(enrolment.user.id)
    assert reset.metadata == {"reason": "Lost their phone; identity checked"}
    assert auth_state.notifications[-1].template == "mfa_reset"
    _, cookies = await auth_service.password_login(normalize_identifier(EMAIL), PASSPHRASE)
    assert cookies.access
    with pytest.raises(ConflictError) as again:
        await MfaService(auth_service).admin_reset(actor, enrolment.user.id, "Twice")
    assert again.value.code == "mfa_not_enrolled"


async def test_secrets_and_codes_never_reach_audits_or_notifications(
    auth_service: AuthService, auth_state: AuthState, auth_clock: FrozenClock
) -> None:
    enrolment = await enrol(auth_service, auth_state, auth_clock)
    next_step(auth_clock)
    code = current_code(enrolment.secret, auth_clock)
    await MfaService(auth_service).verify_challenge(await challenged(auth_service), "totp", code)
    await MfaService(auth_service).verify_challenge(
        await challenged(auth_service), "recovery", enrolment.recovery_codes[2]
    )

    recorded = "".join(event.model_dump_json() for event in auth_state.audit) + "".join(
        message.model_dump_json() for message in auth_state.notifications if message.template.startswith("mfa_")
    )
    for value in (enrolment.secret_text, code, *enrolment.recovery_codes):
        assert value not in recorded
