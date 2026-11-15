import asyncio
import base64
import secrets
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import cast
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import FrozenClock
from motionile.core.db import after_commit
from motionile.core.resources import Resources
from motionile.core.security.cookies import CSRF_COOKIE, MFA_COOKIE
from motionile.core.security.tokens import token_hash
from motionile.entrypoints.api import create_app
from motionile.modules.access import Permission, Role, RolePermission, grant_role_by_key
from motionile.modules.auth import AuthRuntime, MfaFactor, MfaRecoveryCode, Session
from motionile.modules.auth import mfa_service as mfa_service_module
from motionile.modules.auth import service as auth_module
from motionile.modules.auth.mfa_service import USER_FAILURE_LIMIT
from motionile.modules.auth.purge import export_user_mfa, purge_user_auth
from motionile.modules.auth.totp import PERIOD_SECONDS, code_at, matching_step, time_step
from motionile.modules.notifications import FakeDelivery, Notification

PASSPHRASE = secrets.token_urlsafe(24)
REPLACEMENT = secrets.token_urlsafe(24)
CONSENT = {"acceptedTermsVersion": "2026-11-04", "acceptedPrivacyVersion": "2026-11-04"}
EMAIL = "mfa-integration@example.com"
ADMIN_EMAIL = "mfa-admin@example.com"
OWNER_EMAIL = "mfa-owner@example.com"
DESK_EMAIL = "mfa-desk@example.com"
DESK_ROLE = "support_desk"


@pytest.fixture
async def mfa_client(resources: Resources, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    resources.rate_limiter.enabled = False
    resources.clock = FrozenClock(resources.clock.now())
    inbox = FakeDelivery(resources.redis_store)

    def enqueue(fake_resources: Resources, session: AsyncSession, message: Notification) -> None:
        del fake_resources

        async def deliver() -> None:
            await inbox.record(message)

        after_commit(session, deliver)

    monkeypatch.setattr(auth_module, "enqueue_notification", enqueue)
    app = create_app(resources.settings, resources=resources)
    app.state.auth_runtime = AuthRuntime(resources)
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://localhost:8000",
        headers={"Origin": "http://localhost:3000", "X-Turnstile-Token": "test-pass"},
    ) as client:
        yield client
    async with resources.database.transaction() as session:
        await session.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        await session.execute(text("DELETE FROM audit_log WHERE action LIKE 'auth.%'"))
        await session.execute(text("DELETE FROM users"))


def clock_of(resources: Resources) -> FrozenClock:
    clock = resources.clock
    assert isinstance(clock, FrozenClock)
    return clock


def csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}


def current_code(secret: bytes, resources: Resources) -> str:
    return code_at(secret, time_step(resources.clock.now()))


def next_step(resources: Resources) -> None:
    clock_of(resources).advance(timedelta(seconds=PERIOD_SECONDS))


async def read_codes(client: AsyncClient, email: str) -> list[str]:
    response = await client.get(f"/v1/_test/inbox/{email}")
    return [str(message["code"]) for message in response.json()["messages"] if message.get("code")]


async def templates(client: AsyncClient, email: str) -> list[str]:
    response = await client.get(f"/v1/_test/inbox/{email}")
    return [str(message["template"]) for message in response.json()["messages"]]


async def signup(client: AsyncClient, email: str = EMAIL) -> UUID:
    registration = await client.post(
        "/v1/auth/register", json={"name": "Integration", "email": email, "password": PASSPHRASE, **CONSENT}
    )
    assert registration.status_code == 202, registration.text
    verification = await client.post("/v1/auth/verify", json={"code": (await read_codes(client, email))[0]})
    assert verification.status_code == 200, verification.text
    return UUID(verification.json()["id"])


async def enrol(client: AsyncClient, resources: Resources) -> tuple[bytes, list[str]]:
    setup = await client.post("/v1/auth/mfa/totp/setup", headers=csrf(client))
    assert setup.status_code == 200, setup.text
    encoded = setup.json()["secret"]
    secret = base64.b32decode(encoded + "=" * (-len(encoded) % 8))
    confirmed = await client.post(
        "/v1/auth/mfa/totp/confirm", headers=csrf(client), json={"code": current_code(secret, resources)}
    )
    assert confirmed.status_code == 200, confirmed.text
    return secret, confirmed.json()["recoveryCodes"]


async def sign_out(client: AsyncClient) -> None:
    assert (await client.post("/v1/auth/logout", headers=csrf(client))).status_code == 204
    client.cookies.clear()


async def password_login(client: AsyncClient, email: str = EMAIL, password: str = PASSPHRASE) -> int:
    response = await client.post("/v1/auth/login", json={"identifier": email, "password": password})
    if response.status_code == 403:
        assert response.json()["code"] == "mfa_required"
        assert MFA_COOKIE in response.cookies
    return response.status_code


async def test_enrolment_stores_only_ciphertext_and_hashes_and_gates_the_next_login(
    mfa_client: AsyncClient, resources: Resources
) -> None:
    user_id = await signup(mfa_client)
    secret, recovery = await enrol(mfa_client, resources)
    async with resources.database.transaction() as session:
        factor = await session.scalar(select(MfaFactor).where(MfaFactor.user_id == user_id))
        hashes = list(
            await session.scalars(select(MfaRecoveryCode.code_hash).where(MfaRecoveryCode.user_id == user_id))
        )
        verified = list(await session.scalars(select(Session.mfa_verified_at).where(Session.user_id == user_id)))
    assert factor is not None
    assert factor.confirmed_at is not None
    assert secret not in factor.secret_ciphertext
    assert len(hashes) == 10
    assert all(value.startswith("$argon2id$") for value in hashes)
    assert not set(recovery) & set(hashes)
    assert any(value is not None for value in verified)
    assert "mfa_enabled" in await templates(mfa_client, EMAIL)
    await sign_out(mfa_client)

    assert await password_login(mfa_client) == 403
    assert (await mfa_client.get("/v1/auth/me")).status_code == 401
    next_step(resources)
    code = current_code(secret, resources)
    assert (await mfa_client.post("/v1/auth/mfa/verify", json={"code": code})).status_code == 200
    assert (await mfa_client.get("/v1/auth/me")).status_code == 200
    await sign_out(mfa_client)

    assert await password_login(mfa_client) == 403
    replay = await mfa_client.post("/v1/auth/mfa/verify", json={"code": code})
    assert replay.status_code == 401
    assert replay.json()["code"] == "invalid_mfa_code"


async def test_a_recovery_code_works_once_and_a_password_reset_keeps_the_factor(
    mfa_client: AsyncClient, resources: Resources
) -> None:
    user_id = await signup(mfa_client)
    _, recovery = await enrol(mfa_client, resources)
    await sign_out(mfa_client)

    assert await password_login(mfa_client) == 403
    used = await mfa_client.post("/v1/auth/mfa/verify", json={"code": recovery[0], "method": "recovery"})
    assert used.status_code == 200, used.text
    assert "mfa_recovery_used" in await templates(mfa_client, EMAIL)
    status = await mfa_client.get("/v1/auth/mfa")
    assert status.json()["recoveryCodesRemaining"] == 9
    await sign_out(mfa_client)
    assert await password_login(mfa_client) == 403
    again = await mfa_client.post("/v1/auth/mfa/verify", json={"code": recovery[0], "method": "recovery"})
    assert again.status_code == 401

    await resources.redis_store.delete(resources.redis_store.keys.key("otp.cooldown", token_hash(EMAIL).hex()))
    assert (await mfa_client.post("/v1/auth/password/forgot", json={"identifier": EMAIL})).status_code == 202
    reset = await mfa_client.post(
        "/v1/auth/password/reset",
        json={"code": (await read_codes(mfa_client, EMAIL))[0], "newPassword": REPLACEMENT},
    )
    assert reset.status_code == 204, reset.text

    assert await password_login(mfa_client, password=REPLACEMENT) == 403
    async with resources.database.transaction() as session:
        assert await session.scalar(select(MfaFactor.id).where(MfaFactor.user_id == user_id)) is not None


async def test_an_admin_without_mfa_is_refused_until_enrolled_and_cannot_turn_it_off(
    mfa_client: AsyncClient, resources: Resources
) -> None:
    user_id = await signup(mfa_client, ADMIN_EMAIL)
    async with resources.database.transaction() as session:
        await grant_role_by_key(session, resources.redis_store, user_id, "admin")

    refused = await mfa_client.get("/v1/admin/users")
    assert refused.status_code == 403
    assert refused.json()["code"] == "mfa_enrollment_required"
    status = await mfa_client.get("/v1/auth/mfa")
    assert status.json() == {
        "enrolled": False,
        "required": True,
        "recoveryCodesRemaining": 0,
        "confirmedAt": None,
    }

    secret, _ = await enrol(mfa_client, resources)

    assert (await mfa_client.get("/v1/admin/users")).status_code == 200
    next_step(resources)
    disable = await mfa_client.post(
        "/v1/auth/mfa/disable", headers=csrf(mfa_client), json={"code": current_code(secret, resources)}
    )
    assert disable.status_code == 409
    assert disable.json()["code"] == "mfa_required_by_role"
    refreshed = await mfa_client.post("/v1/auth/refresh", headers=csrf(mfa_client))
    assert refreshed.status_code == 204
    assert (await mfa_client.get("/v1/admin/users")).status_code == 200


async def test_an_admin_reset_removes_the_factor_signs_the_user_out_and_is_audited(
    mfa_client: AsyncClient, resources: Resources
) -> None:
    target_id = await signup(mfa_client)
    await enrol(mfa_client, resources)
    await sign_out(mfa_client)
    admin_id = await signup(mfa_client, ADMIN_EMAIL)
    async with resources.database.transaction() as session:
        await grant_role_by_key(session, resources.redis_store, admin_id, "admin")
    await enrol(mfa_client, resources)

    missing_reason = await mfa_client.post(
        f"/v1/admin/users/{target_id}/mfa/reset", headers=csrf(mfa_client), json={"reason": ""}
    )
    assert missing_reason.status_code == 422
    reset = await mfa_client.post(
        f"/v1/admin/users/{target_id}/mfa/reset",
        headers=csrf(mfa_client),
        json={"reason": "Lost the phone; identity checked by support"},
    )
    assert reset.status_code == 204, reset.text

    async with resources.database.transaction() as session:
        assert await session.scalar(select(MfaFactor.id).where(MfaFactor.user_id == target_id)) is None
        remaining = await session.scalar(
            text("SELECT count(*) FROM mfa_recovery_codes WHERE user_id = :id"), {"id": target_id}
        )
        active = await session.scalar(
            text("SELECT count(*) FROM sessions WHERE user_id = :id AND revoked_at IS NULL"), {"id": target_id}
        )
        metadata = await session.scalar(
            text("SELECT metadata FROM audit_log WHERE action = 'auth.mfa.reset' AND target_id = :id"),
            {"id": str(target_id)},
        )
    assert remaining == 0
    assert active == 0
    assert metadata == {"reason": "Lost the phone; identity checked by support"}
    assert "mfa_reset" in await templates(mfa_client, EMAIL)
    await sign_out(mfa_client)
    assert await password_login(mfa_client) == 200


def count_code_checks(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    checked: list[str] = []

    def counting(secret: bytes, code: str, moment: datetime, *, last_used_step: int | None) -> int | None:
        checked.append(code)
        return matching_step(secret, code, moment, last_used_step=last_used_step)

    monkeypatch.setattr(mfa_service_module, "matching_step", counting)
    return checked


def wrong_code(valid: str) -> str:
    return "000000" if valid != "000000" else "111111"


async def challenge_ticket(client: AsyncClient) -> str:
    response = await client.post("/v1/auth/login", json={"identifier": EMAIL, "password": PASSPHRASE})
    assert response.status_code == 403, response.text
    ticket = response.cookies.get(MFA_COOKIE)
    assert ticket
    return ticket


async def test_concurrent_wrong_codes_across_tickets_are_checked_at_most_ten_times(
    mfa_client: AsyncClient, resources: Resources, monkeypatch: pytest.MonkeyPatch
) -> None:
    await signup(mfa_client)
    secret, _ = await enrol(mfa_client, resources)
    await sign_out(mfa_client)
    next_step(resources)
    wrong = wrong_code(current_code(secret, resources))
    tickets = [await challenge_ticket(mfa_client) for _ in range(USER_FAILURE_LIMIT + 5)]
    mfa_client.cookies.clear()
    checked = count_code_checks(monkeypatch)

    responses = await asyncio.gather(
        *(
            mfa_client.post("/v1/auth/mfa/verify", json={"code": wrong}, headers={"Cookie": f"{MFA_COOKIE}={ticket}"})
            for ticket in tickets
        )
    )

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [401] * USER_FAILURE_LIMIT + [429] * (len(tickets) - USER_FAILURE_LIMIT)
    assert len(checked) == USER_FAILURE_LIMIT
    limited = next(response for response in responses if response.status_code == 429)
    assert limited.json()["code"] == "rate_limited"
    assert limited.headers["ratelimit-limit"] == str(USER_FAILURE_LIMIT)
    assert limited.headers["ratelimit-remaining"] == "0"
    assert 0 < int(limited.headers["retry-after"]) <= 3600
    assert limited.headers["retry-after"] == limited.headers["ratelimit-reset"]
    fresh = await challenge_ticket(mfa_client)
    mfa_client.cookies.clear()
    valid = await mfa_client.post(
        "/v1/auth/mfa/verify",
        json={"code": current_code(secret, resources)},
        headers={"Cookie": f"{MFA_COOKIE}={fresh}"},
    )
    assert valid.status_code == 429
    assert len(checked) == USER_FAILURE_LIMIT


async def test_disable_and_recovery_code_regeneration_share_the_failure_budget(
    mfa_client: AsyncClient, resources: Resources, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id = await signup(mfa_client)
    secret, _ = await enrol(mfa_client, resources)
    next_step(resources)
    valid = current_code(secret, resources)
    checked = count_code_checks(monkeypatch)

    responses = await asyncio.gather(
        *(
            mfa_client.post("/v1/auth/mfa/disable", headers=csrf(mfa_client), json={"code": wrong_code(valid)})
            for _ in range(6)
        ),
        *(
            mfa_client.post("/v1/auth/mfa/recovery-codes", headers=csrf(mfa_client), json={"code": wrong_code(valid)})
            for _ in range(6)
        ),
    )

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [401] * USER_FAILURE_LIMIT + [429] * (len(responses) - USER_FAILURE_LIMIT)
    assert len(checked) == USER_FAILURE_LIMIT
    refused = await mfa_client.post("/v1/auth/mfa/disable", headers=csrf(mfa_client), json={"code": valid})
    assert refused.status_code == 429
    assert len(checked) == USER_FAILURE_LIMIT
    async with resources.database.transaction() as session:
        assert await session.scalar(select(MfaFactor.id).where(MfaFactor.user_id == user_id)) is not None


async def enrolled_with_role(client: AsyncClient, resources: Resources, email: str, role_key: str) -> UUID:
    user_id = await signup(client, email)
    async with resources.database.transaction() as session:
        await grant_role_by_key(session, resources.redis_store, user_id, role_key)
    await enrol(client, resources)
    return user_id


async def reset_mfa(client: AsyncClient, target_id: UUID) -> Response:
    return await client.post(
        f"/v1/admin/users/{target_id}/mfa/reset",
        headers=csrf(client),
        json={"reason": "Lost the phone; identity checked by support"},
    )


async def factor_exists(resources: Resources, user_id: UUID) -> bool:
    async with resources.database.transaction() as session:
        return await session.scalar(select(MfaFactor.id).where(MfaFactor.user_id == user_id)) is not None


async def mfa_enrolled_in_detail(client: AsyncClient, user_id: UUID) -> bool:
    response = await client.get(f"/v1/admin/users/{user_id}")
    assert response.status_code == 200, response.text
    enrolled = response.json()["mfaEnrolled"]
    assert isinstance(enrolled, bool)
    return enrolled


async def test_the_admin_user_detail_reports_only_a_confirmed_factor_as_enrolled(
    mfa_client: AsyncClient, resources: Resources
) -> None:
    pending_id = await signup(mfa_client, DESK_EMAIL)
    assert (await mfa_client.post("/v1/auth/mfa/totp/setup", headers=csrf(mfa_client))).status_code == 200
    await sign_out(mfa_client)
    target_id = await signup(mfa_client)
    await enrol(mfa_client, resources)
    await sign_out(mfa_client)
    admin_id = await enrolled_with_role(mfa_client, resources, ADMIN_EMAIL, "admin")

    assert await mfa_enrolled_in_detail(mfa_client, target_id) is True
    assert await mfa_enrolled_in_detail(mfa_client, pending_id) is False
    assert await mfa_enrolled_in_detail(mfa_client, admin_id) is True
    assert (await reset_mfa(mfa_client, target_id)).status_code == 204
    assert await mfa_enrolled_in_detail(mfa_client, target_id) is False


async def test_an_admin_cannot_reset_their_own_mfa(mfa_client: AsyncClient, resources: Resources) -> None:
    admin_id = await enrolled_with_role(mfa_client, resources, ADMIN_EMAIL, "admin")

    response = await reset_mfa(mfa_client, admin_id)

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "mfa_self_reset_forbidden"
    assert response.json()["type"] == "urn:motionile:problem:mfa_self_reset_forbidden"
    assert await factor_exists(resources, admin_id)
    assert (await mfa_client.get("/v1/admin/users")).status_code == 200


async def test_an_admin_cannot_reset_a_super_admin(mfa_client: AsyncClient, resources: Resources) -> None:
    owner_id = await enrolled_with_role(mfa_client, resources, OWNER_EMAIL, "super_admin")
    await sign_out(mfa_client)
    await enrolled_with_role(mfa_client, resources, ADMIN_EMAIL, "admin")

    response = await reset_mfa(mfa_client, owner_id)

    assert response.status_code == 403, response.text
    assert response.json()["code"] == "mfa_reset_forbidden"
    assert await factor_exists(resources, owner_id)
    async with resources.database.transaction() as session:
        audited = await session.scalar(
            text("SELECT count(*) FROM audit_log WHERE action = 'auth.mfa.reset' AND target_id = :id"),
            {"id": str(owner_id)},
        )
    assert audited == 0


async def test_a_reset_needs_every_admin_permission_of_the_target(
    mfa_client: AsyncClient, resources: Resources
) -> None:
    async with resources.database.transaction() as session:
        role = Role(key=DESK_ROLE, name="Support desk", is_system=False)
        session.add(role)
        await session.flush()
        permission_id = await session.scalar(select(Permission.id).where(Permission.key == "users.manage"))
        assert permission_id is not None
        session.add(RolePermission(role_id=role.id, permission_id=permission_id))
    try:
        admin_id = await enrolled_with_role(mfa_client, resources, ADMIN_EMAIL, "admin")
        await sign_out(mfa_client)
        desk_id = await enrolled_with_role(mfa_client, resources, DESK_EMAIL, DESK_ROLE)

        refused = await reset_mfa(mfa_client, admin_id)

        assert refused.status_code == 403, refused.text
        assert refused.json()["code"] == "mfa_reset_forbidden"
        assert await factor_exists(resources, admin_id)
        assert await factor_exists(resources, desk_id)
    finally:
        async with resources.database.transaction() as session:
            await session.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
            await session.execute(text("DELETE FROM audit_log WHERE action LIKE 'auth.%'"))
            await session.execute(text("DELETE FROM users"))
            await session.execute(text("DELETE FROM roles WHERE key = :key"), {"key": DESK_ROLE})


async def test_the_purge_removes_factors_and_the_export_shows_only_the_enrolment(
    mfa_client: AsyncClient, resources: Resources
) -> None:
    user_id = await signup(mfa_client)
    await enrol(mfa_client, resources)

    async with resources.database.transaction() as session:
        exported = await export_user_mfa(session, user_id)
        await purge_user_auth(resources, session, user_id)
        factors = await session.scalar(text("SELECT count(*) FROM mfa_factors WHERE user_id = :id"), {"id": user_id})
        codes = await session.scalar(
            text("SELECT count(*) FROM mfa_recovery_codes WHERE user_id = :id"), {"id": user_id}
        )
        after = await export_user_mfa(session, user_id)

    record = cast("dict[str, object]", exported)
    assert set(record) == {"enrolled", "confirmed_at"}
    assert record["enrolled"] is True
    assert isinstance(record["confirmed_at"], str)
    assert factors == 0
    assert codes == 0
    assert after == {"enrolled": False, "confirmed_at": None}
