import secrets
from collections.abc import AsyncIterator
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import FrozenClock
from motionile.core.db import after_commit
from motionile.core.errors import UnauthorizedError
from motionile.core.resources import Resources
from motionile.core.security.cookies import CSRF_COOKIE
from motionile.entrypoints.api import create_app
from motionile.modules.auth import AuthRuntime
from motionile.modules.auth import service as auth_module
from motionile.modules.integrations import InvalidTokenError, integrations_service_for
from motionile.modules.integrations.pkce import s256_challenge
from motionile.modules.notifications import FakeDelivery, Notification

PASSPHRASE = secrets.token_urlsafe(24)
VERIFIER = secrets.token_urlsafe(48)
REDIRECT = "https://claude.ai/api/mcp/auth_callback"
CONSENT = {"acceptedTermsVersion": "2026-11-04", "acceptedPrivacyVersion": "2026-11-04"}


@pytest.fixture
async def api(resources: Resources, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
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
        await session.execute(text("DELETE FROM audit_log WHERE action LIKE 'auth.%' OR action LIKE 'integrations.%'"))
        await session.execute(text("DELETE FROM users"))
        await session.execute(text("DELETE FROM mcp_clients"))


async def sign_up(client: AsyncClient, email: str = "oauth@example.com") -> None:
    registered = await client.post(
        "/v1/auth/register", json={"name": "OAuth", "email": email, "password": PASSPHRASE, **CONSENT}
    )
    assert registered.status_code == 202, registered.text
    messages = (await client.get(f"/v1/_test/inbox/{email}")).json()["messages"]
    code = next(str(message["code"]) for message in messages if message.get("code"))
    verified = await client.post("/v1/auth/verify", json={"code": code})
    assert verified.status_code == 200, verified.text


def query_of(url: str) -> dict[str, str]:
    return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}


async def connect(api: AsyncClient, resources: Resources) -> tuple[str, dict[str, object]]:
    registration = await api.post(
        "/v1/oauth/register",
        json={"client_name": "Claude", "redirect_uris": [REDIRECT], "token_endpoint_auth_method": "none"},
    )
    assert registration.status_code == 201, registration.text
    client_id = str(registration.json()["client_id"])
    authorize = await api.get(
        "/v1/oauth/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "response_type": "code",
            "code_challenge": s256_challenge(VERIFIER),
            "code_challenge_method": "S256",
            "resource": resources.settings.mcp.resource_url,
            "scope": "videos:read videos:create offline_access",
            "state": "xyz",
        },
    )
    assert authorize.status_code == 302
    request_id = query_of(authorize.headers["location"])["request"]
    consent = await api.get(f"/v1/oauth/requests/{request_id}")
    assert consent.status_code == 200, consent.text
    assert [scope["scope"] for scope in consent.json()["scopes"]] == ["videos:read", "videos:create"]
    approved = await api.post(
        f"/v1/oauth/requests/{request_id}/approve",
        json={"scopes": ["videos:read"], "dailyCreditLimit": 150},
        headers={"X-CSRF-Token": api.cookies[CSRF_COOKIE]},
    )
    assert approved.status_code == 200, approved.text
    redirect = query_of(approved.json()["redirectUrl"])
    assert redirect["state"] == "xyz"
    assert redirect["iss"] == resources.settings.oauth_issuer
    token = await api.post(
        "/v1/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": redirect["code"],
            "redirect_uri": REDIRECT,
            "code_verifier": VERIFIER,
            "resource": resources.settings.mcp.resource_url,
            "client_id": client_id,
        },
    )
    assert token.status_code == 200, token.text
    return client_id, token.json()


async def test_discovery_registration_consent_token_refresh_and_revocation(
    api: AsyncClient, resources: Resources
) -> None:
    metadata = await api.get("/.well-known/oauth-authorization-server")
    assert metadata.json()["issuer"] == resources.settings.oauth_issuer
    await sign_up(api)
    client_id, tokens = await connect(api, resources)
    assert tokens["scope"] == "videos:read"
    service = integrations_service_for(resources)
    principal = await service.authenticate_bearer(str(tokens["access_token"]))
    assert principal.scopes == frozenset({"videos:read"})
    assert principal.daily_credit_limit == 150
    with pytest.raises(UnauthorizedError):
        await AuthRuntime(resources).tokens.verify(str(tokens["access_token"]))
    refreshed = await api.post(
        "/v1/oauth/token",
        data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client_id},
    )
    assert refreshed.status_code == 200, refreshed.text
    assert isinstance(resources.clock, FrozenClock)
    resources.clock.advance(timedelta(seconds=11))
    reused = await api.post(
        "/v1/oauth/token",
        data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client_id},
    )
    assert reused.status_code == 400
    assert reused.json()["error"] == "invalid_grant"
    with pytest.raises(InvalidTokenError):
        await service.authenticate_bearer(str(refreshed.json()["access_token"]))
    grants = await api.get("/v1/integrations/grants")
    assert grants.json()["items"] == []


async def test_user_revocation_and_api_keys(api: AsyncClient, resources: Resources) -> None:
    await sign_up(api, "keys@example.com")
    _, tokens = await connect(api, resources)
    csrf = {"X-CSRF-Token": api.cookies[CSRF_COOKIE]}
    (grant,) = (await api.get("/v1/integrations/grants")).json()["items"]
    updated = await api.patch(f"/v1/integrations/grants/{grant['id']}", json={"dailyCreditLimit": 20}, headers=csrf)
    assert updated.json()["dailyCreditLimit"] == 20
    revoked = await api.delete(f"/v1/integrations/grants/{grant['id']}", headers=csrf)
    assert revoked.status_code == 204
    service = integrations_service_for(resources)
    with pytest.raises(InvalidTokenError):
        await service.authenticate_bearer(str(tokens["access_token"]))
    created = await api.post("/v1/integrations/api-keys", json={"name": "ci", "scopes": ["videos:read"]}, headers=csrf)
    assert created.status_code == 201, created.text
    assert created.headers["cache-control"] == "no-store"
    key = str(created.json()["key"])
    assert (await service.authenticate_bearer(key)).scopes == frozenset({"videos:read"})
    listed = (await api.get("/v1/integrations/api-keys")).json()["items"]
    assert "key" not in listed[0]
    removed = await api.delete(f"/v1/integrations/api-keys/{listed[0]['id']}", headers=csrf)
    assert removed.status_code == 204
    with pytest.raises(InvalidTokenError):
        await service.authenticate_bearer(key)
    no_csrf = await api.post("/v1/integrations/api-keys", json={"name": "ci", "scopes": ["videos:read"]})
    assert no_csrf.status_code == 403
