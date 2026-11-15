import base64
import secrets
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import cast
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import FrozenClock
from motionile.core.db import after_commit
from motionile.core.resources import Resources
from motionile.core.security.cookies import CSRF_COOKIE, MFA_COOKIE
from motionile.core.security.tokens import token_hash
from motionile.entrypoints.api import create_app
from motionile.modules.access import grant_role_by_key
from motionile.modules.auth import AuthRuntime, MfaFactor, MfaRecoveryCode, Session
from motionile.modules.auth import service as auth_module
from motionile.modules.auth.purge import export_user_mfa, purge_user_auth
from motionile.modules.auth.totp import PERIOD_SECONDS, code_at, time_step
from motionile.modules.notifications import FakeDelivery, Notification

PASSPHRASE = secrets.token_urlsafe(24)
REPLACEMENT = secrets.token_urlsafe(24)
CONSENT = {"acceptedTermsVersion": "2026-11-04", "acceptedPrivacyVersion": "2026-11-04"}
EMAIL = "mfa-integration@example.com"
ADMIN_EMAIL = "mfa-admin@example.com"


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
