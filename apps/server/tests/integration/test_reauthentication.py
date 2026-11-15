import base64
import secrets
from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import FrozenClock
from motionile.core.db import after_commit
from motionile.core.events import DomainEvent
from motionile.core.resources import Resources
from motionile.core.security.cookies import CSRF_COOKIE
from motionile.core.security.reauthentication import REAUTHENTICATION_MAX_AGE
from motionile.core.security.tokens import token_hash
from motionile.entrypoints.api import create_app
from motionile.modules.audit import AuditLogEntry
from motionile.modules.auth import AuthRuntime, SessionsRevokedEverywhere
from motionile.modules.auth import service as auth_module
from motionile.modules.auth.mfa_service import USER_FAILURE_LIMIT
from motionile.modules.auth.totp import PERIOD_SECONDS, code_at, time_step
from motionile.modules.integrations import integrations_service_for
from motionile.modules.integrations.api_keys import api_key_digest
from motionile.modules.integrations.cache import PrincipalCache
from motionile.modules.integrations.domain import IntegrationsConfig
from motionile.modules.integrations.exceptions import InvalidTokenError
from motionile.modules.integrations.hooks import SESSIONS_SUBSCRIPTION_NAME, revoke_for_sessions_revoked
from motionile.modules.notifications import FakeDelivery, Notification
from motionile.modules.users import service as users_module

PASSPHRASE = secrets.token_urlsafe(24)
CONSENT = {"acceptedTermsVersion": "2026-11-04", "acceptedPrivacyVersion": "2026-11-04"}
EMAIL = "reauth-integration@example.com"
SECOND_EMAIL = "reauth-second@example.com"
STALE = REAUTHENTICATION_MAX_AGE + timedelta(seconds=1)


@pytest.fixture
async def reauth_client(resources: Resources, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    resources.rate_limiter.enabled = False
    resources.clock = FrozenClock(resources.clock.now())
    inbox = FakeDelivery(resources.redis_store)

    def enqueue(fake_resources: Resources, session: AsyncSession, message: Notification) -> None:
        del fake_resources

        async def deliver() -> None:
            await inbox.record(message)

        after_commit(session, deliver)

    monkeypatch.setattr(auth_module, "enqueue_notification", enqueue)
    monkeypatch.setattr(users_module, "enqueue_notification", enqueue)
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
        await session.execute(text("DELETE FROM audit_log WHERE action LIKE 'auth.%' OR action LIKE 'users.%'"))
        await session.execute(text("DELETE FROM users"))


def go_stale(resources: Resources) -> None:
    clock = resources.clock
    assert isinstance(clock, FrozenClock)
    clock.advance(STALE)


def next_step(resources: Resources) -> None:
    clock = resources.clock
    assert isinstance(clock, FrozenClock)
    clock.advance(timedelta(seconds=PERIOD_SECONDS))


def csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}


async def inbox_codes(client: AsyncClient, email: str) -> list[str]:
    response = await client.get(f"/v1/_test/inbox/{email}")
    return [str(message["code"]) for message in response.json()["messages"] if message.get("code")]


async def clear_cooldown(resources: Resources, email: str) -> None:
    store = resources.redis_store
    await store.delete(store.keys.key("otp.cooldown", token_hash(email).hex()))


async def signup(client: AsyncClient) -> UUID:
    registration = await client.post(
        "/v1/auth/register", json={"name": "Integration", "email": EMAIL, "password": PASSPHRASE, **CONSENT}
    )
    assert registration.status_code == 202, registration.text
    verification = await client.post("/v1/auth/verify", json={"code": (await inbox_codes(client, EMAIL))[0]})
    assert verification.status_code == 200, verification.text
    return UUID(verification.json()["id"])


def assert_reauthentication_required(response: Response) -> None:
    assert response.status_code == 403, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "reauthentication_required"
    assert response.json()["maxAgeSeconds"] == 600


async def confirm_with_password(client: AsyncClient) -> None:
    confirmed = await client.post(
        "/v1/auth/reauthentication", headers=csrf(client), json={"method": "password", "password": PASSPHRASE}
    )
    assert confirmed.status_code == 200, confirmed.text


async def test_the_four_mfa_management_routes_need_a_recent_authentication(
    reauth_client: AsyncClient, resources: Resources
) -> None:
    await signup(reauth_client)
    setup = await reauth_client.post("/v1/auth/mfa/totp/setup", headers=csrf(reauth_client))
    assert setup.status_code == 200, setup.text
    encoded = setup.json()["secret"]
    secret = base64.b32decode(encoded + "=" * (-len(encoded) % 8))
    go_stale(resources)
    code = code_at(secret, time_step(resources.clock.now()))

    assert_reauthentication_required(await reauth_client.post("/v1/auth/mfa/totp/setup", headers=csrf(reauth_client)))
    assert_reauthentication_required(
        await reauth_client.post("/v1/auth/mfa/totp/confirm", headers=csrf(reauth_client), json={"code": code})
    )
    await confirm_with_password(reauth_client)
    confirmed = await reauth_client.post("/v1/auth/mfa/totp/confirm", headers=csrf(reauth_client), json={"code": code})
    assert confirmed.status_code == 200, confirmed.text

    go_stale(resources)
    next_step(resources)
    code = code_at(secret, time_step(resources.clock.now()))
    assert_reauthentication_required(
        await reauth_client.post("/v1/auth/mfa/recovery-codes", headers=csrf(reauth_client), json={"code": code})
    )
    assert_reauthentication_required(
        await reauth_client.post(
            "/v1/auth/mfa/disable", headers=csrf(reauth_client), json={"code": code, "method": "totp"}
        )
    )
    refused = await reauth_client.post(
        "/v1/auth/reauthentication", headers=csrf(reauth_client), json={"method": "password", "password": PASSPHRASE}
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "reauthentication_factor_required"
    factor = await reauth_client.post(
        "/v1/auth/reauthentication", headers=csrf(reauth_client), json={"method": "totp", "code": code}
    )
    assert factor.status_code == 200, factor.text
    next_step(resources)
    code = code_at(secret, time_step(resources.clock.now()))
    replaced = await reauth_client.post("/v1/auth/mfa/recovery-codes", headers=csrf(reauth_client), json={"code": code})
    assert replaced.status_code == 200, replaced.text
    next_step(resources)
    disabled = await reauth_client.post(
        "/v1/auth/mfa/disable",
        headers=csrf(reauth_client),
        json={"code": code_at(secret, time_step(resources.clock.now())), "method": "totp"},
    )
    assert disabled.status_code == 204, disabled.text


async def test_wrong_authenticator_codes_for_reauthentication_spend_the_mfa_budget(
    reauth_client: AsyncClient, resources: Resources
) -> None:
    user_id = await signup(reauth_client)
    setup = await reauth_client.post("/v1/auth/mfa/totp/setup", headers=csrf(reauth_client))
    encoded = setup.json()["secret"]
    secret = base64.b32decode(encoded + "=" * (-len(encoded) % 8))
    await reauth_client.post(
        "/v1/auth/mfa/totp/confirm",
        headers=csrf(reauth_client),
        json={"code": code_at(secret, time_step(resources.clock.now()))},
    )
    go_stale(resources)
    next_step(resources)
    valid = code_at(secret, time_step(resources.clock.now()))
    wrong = "000000" if valid != "000000" else "111111"

    for _ in range(USER_FAILURE_LIMIT):
        refused = await reauth_client.post(
            "/v1/auth/reauthentication", headers=csrf(reauth_client), json={"method": "totp", "code": wrong}
        )
        assert refused.json()["code"] == "invalid_mfa_code"
    limited = await reauth_client.post(
        "/v1/auth/reauthentication", headers=csrf(reauth_client), json={"method": "totp", "code": valid}
    )

    assert limited.status_code == 429
    assert limited.headers["RateLimit-Remaining"] == "0"
    store = resources.redis_store
    assert await store.get(store.keys.key("auth.mfa_failures", user_id)) == str(USER_FAILURE_LIMIT).encode()


async def test_contact_changes_need_a_recent_authentication_and_accept_a_code_to_the_primary_contact(
    reauth_client: AsyncClient, resources: Resources
) -> None:
    await signup(reauth_client)
    go_stale(resources)

    assert_reauthentication_required(
        await reauth_client.post(
            "/v1/users/me/contacts", headers=csrf(reauth_client), json={"identifier": SECOND_EMAIL}
        )
    )
    await clear_cooldown(resources, EMAIL)
    sent = await reauth_client.post("/v1/auth/reauthentication/code", headers=csrf(reauth_client))
    assert sent.status_code == 202, sent.text
    confirmed = await reauth_client.post(
        "/v1/auth/reauthentication",
        headers=csrf(reauth_client),
        json={"method": "otp", "code": (await inbox_codes(reauth_client, EMAIL))[-1]},
    )
    assert confirmed.status_code == 200, confirmed.text

    requested = await reauth_client.post(
        "/v1/users/me/contacts", headers=csrf(reauth_client), json={"identifier": SECOND_EMAIL}
    )
    assert requested.status_code == 202, requested.text
    verified = await reauth_client.post(
        "/v1/users/me/contacts/verify",
        headers=csrf(reauth_client),
        json={
            "challengeToken": requested.json()["challengeToken"],
            "code": (await inbox_codes(reauth_client, SECOND_EMAIL))[-1],
        },
    )
    assert verified.status_code == 201, verified.text
    contact_id = verified.json()["id"]

    go_stale(resources)
    assert_reauthentication_required(
        await reauth_client.put(f"/v1/users/me/contacts/{contact_id}/primary", headers=csrf(reauth_client))
    )
    assert_reauthentication_required(
        await reauth_client.delete(f"/v1/users/me/contacts/{contact_id}", headers=csrf(reauth_client))
    )
    await confirm_with_password(reauth_client)
    removed = await reauth_client.delete(f"/v1/users/me/contacts/{contact_id}", headers=csrf(reauth_client))
    assert removed.status_code == 204, removed.text


async def test_session_and_sign_in_method_changes_need_a_recent_authentication(
    reauth_client: AsyncClient, resources: Resources
) -> None:
    user_id = await signup(reauth_client)
    go_stale(resources)

    assert_reauthentication_required(await reauth_client.post("/v1/auth/logout-all", headers=csrf(reauth_client)))
    assert_reauthentication_required(
        await reauth_client.post(
            "/v1/auth/oauth/google/start",
            headers=csrf(reauth_client),
            json={"next": "/settings/security", "intent": "link"},
        )
    )
    assert_reauthentication_required(await reauth_client.delete("/v1/auth/oauth/google", headers=csrf(reauth_client)))
    await confirm_with_password(reauth_client)
    started = await reauth_client.post(
        "/v1/auth/oauth/google/start",
        headers=csrf(reauth_client),
        json={"next": "/settings/security", "intent": "link"},
    )
    assert started.status_code == 200, started.text
    assert (await reauth_client.post("/v1/auth/logout-all", headers=csrf(reauth_client))).status_code == 204

    async with resources.database.transaction() as session:
        actions = list(
            await session.scalars(
                select(AuditLogEntry.action).where(
                    AuditLogEntry.actor_user_id == user_id, AuditLogEntry.action.like("auth.reauth%")
                )
            )
        )
    assert actions == ["auth.reauthenticated"]


class CapturingDeferrer:
    def __init__(self) -> None:
        self.deferred: list[tuple[str, DomainEvent]] = []

    async def defer(self, subscription_name: str, event: DomainEvent) -> None:
        self.deferred.append((subscription_name, event))


async def test_signing_out_everywhere_revokes_api_keys_created_after_a_confirmation(
    reauth_client: AsyncClient, resources: Resources, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture = CapturingDeferrer()
    monkeypatch.setattr(resources.events, "deferrer", capture)
    user_id = await signup(reauth_client)
    go_stale(resources)
    body = {"name": "Script", "scopes": ["videos:read"]}

    assert_reauthentication_required(
        await reauth_client.post("/v1/integrations/api-keys", headers=csrf(reauth_client), json=body)
    )
    await confirm_with_password(reauth_client)
    created = await reauth_client.post("/v1/integrations/api-keys", headers=csrf(reauth_client), json=body)
    assert created.status_code == 201, created.text
    key = created.json()["key"]
    integrations = integrations_service_for(resources)
    assert (await integrations.authenticate_bearer(key)).user_id == user_id
    assert (await reauth_client.post("/v1/auth/logout-all", headers=csrf(reauth_client))).status_code == 204

    revocations = [event for name, event in capture.deferred if name == SESSIONS_SUBSCRIPTION_NAME]
    assert revocations == [SessionsRevokedEverywhere(user_id=user_id, reason="logout_all")]
    event = revocations[0]
    assert isinstance(event, SessionsRevokedEverywhere)
    await revoke_for_sessions_revoked(resources, event)

    digest = api_key_digest(key)
    assert digest is not None
    cache = PrincipalCache(resources.redis_store, IntegrationsConfig.from_settings(resources.settings).deny_ttl)
    assert await cache.api_key_denied(digest)
    async with resources.database.transaction() as session:
        revoked = await session.scalar(
            text("SELECT revoked_at IS NOT NULL FROM api_keys WHERE user_id = :user_id"), {"user_id": user_id}
        )
    assert revoked is True
    with pytest.raises(InvalidTokenError):
        await integrations.authenticate_bearer(key)
    async with resources.database.transaction() as session:
        await session.execute(text("DELETE FROM api_keys WHERE user_id = :user_id"), {"user_id": user_id})
