import asyncio
import secrets
import socket
import time
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
import pytest
import uvicorn
from fastapi import FastAPI
from httpx import ASGITransport
from mcp import Client
from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import FrozenClock
from motionile.core.config import McpSettings, Settings
from motionile.core.db import after_commit
from motionile.core.errors import UnauthorizedError
from motionile.core.resources import Resources, build_resources
from motionile.core.security.cookies import ACCESS_COOKIE, CSRF_COOKIE
from motionile.entrypoints.api import create_app as create_api_app
from motionile.entrypoints.mcp import create_app as create_mcp_app
from motionile.mcp.scopes import CATALOG_READ, CREDITS_READ, DEFAULT_SCOPES, TOOL_SCOPES, VIDEOS_CREATE, VIDEOS_READ
from motionile.modules.auth import AuthRuntime
from motionile.modules.auth import service as auth_module
from motionile.modules.integrations.scopes import OFFLINE_ACCESS, canonical_scopes
from motionile.modules.notifications import FakeDelivery, Notification

LOOPBACK = "127.0.0.1"
BROWSER_ORIGIN = "http://localhost:3000"
BROWSER_BASE = "https://localhost:8000"
REDIRECT_URI = f"http://{LOOPBACK}/callback"
STARTUP_POLLS = 400
STARTUP_POLL_SECONDS = 0.05
PASSPHRASE = secrets.token_urlsafe(24)
REQUESTED = DEFAULT_SCOPES
APPROVED = (CATALOG_READ, VIDEOS_READ, CREDITS_READ)
DAILY_LIMIT = 25
REUSE_AFTER_GRACE = timedelta(seconds=11)
MODERN = "2026-07-28"
CONSENT = {"acceptedTermsVersion": "2026-11-04", "acceptedPrivacyVersion": "2026-11-04"}


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((LOOPBACK, 0))
        return int(probe.getsockname()[1])


def query_of(url: str) -> dict[str, str]:
    return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}


def flow_settings(settings: Settings, api_port: int, mcp_port: int) -> Settings:
    return settings.model_copy(
        update={
            "auth": settings.auth.model_copy(update={"api_origin": f"http://{LOOPBACK}:{api_port}"}),
            "mcp": McpSettings(
                resource_url=f"http://{LOOPBACK}:{mcp_port}/mcp",
                allowed_hosts=(f"{LOOPBACK}:*",),
                request_state_keys=(),
            ),
        }
    )


@asynccontextmanager
async def serving(app: FastAPI, port: int) -> AsyncGenerator[None]:
    server = uvicorn.Server(uvicorn.Config(app, host=LOOPBACK, port=port, log_level="warning", lifespan="on"))
    task = asyncio.create_task(server.serve())
    for _ in range(STARTUP_POLLS):
        if server.started:
            break
        await asyncio.sleep(STARTUP_POLL_SECONDS)
    assert server.started
    try:
        yield
    finally:
        server.should_exit = True
        await task


@dataclass
class MemoryTokens:
    tokens: OAuthToken | None = None
    client: OAuthClientInformationFull | None = None

    async def get_tokens(self) -> OAuthToken | None:
        return self.tokens

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.tokens = tokens

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self.client

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self.client = client_info

    @property
    def access_token(self) -> str:
        assert self.tokens is not None
        return self.tokens.access_token

    @property
    def refresh_token(self) -> str:
        assert self.tokens is not None
        assert self.tokens.refresh_token is not None
        return self.tokens.refresh_token

    @property
    def client_id(self) -> str:
        assert self.client is not None
        assert self.client.client_id is not None
        return self.client.client_id


@dataclass
class ConsentBrowser:
    browser: httpx.AsyncClient
    approve: tuple[str, ...]
    daily_credit_limit: int
    authorize_queries: list[dict[str, str]] = field(default_factory=list[dict[str, str]])
    requested_scopes: list[str] = field(default_factory=list[str])
    redirect_url: str | None = None

    async def open(self, authorization_url: str) -> None:
        self.authorize_queries.append(query_of(authorization_url))
        parts = urlsplit(authorization_url)
        authorize = await self.browser.get(f"{parts.path}?{parts.query}")
        assert authorize.status_code == 302, authorize.text
        request_id = query_of(authorize.headers["location"])["request"]
        consent = await self.browser.get(f"/v1/oauth/requests/{request_id}")
        assert consent.status_code == 200, consent.text
        self.requested_scopes = [item["scope"] for item in consent.json()["scopes"]]
        approved = await self.browser.post(
            f"/v1/oauth/requests/{request_id}/approve",
            json={"scopes": list(self.approve), "dailyCreditLimit": self.daily_credit_limit},
            headers={"X-CSRF-Token": self.browser.cookies[CSRF_COOKIE]},
        )
        assert approved.status_code == 200, approved.text
        self.redirect_url = str(approved.json()["redirectUrl"])

    async def callback(self) -> AuthorizationCodeResult:
        assert self.redirect_url is not None
        redirect = query_of(self.redirect_url)
        return AuthorizationCodeResult(code=redirect["code"], state=redirect.get("state"), iss=redirect.get("iss"))


@dataclass
class Stack:
    resources: Resources
    clock: FrozenClock
    api_url: str
    mcp_endpoint: str
    browser: httpx.AsyncClient

    @property
    def issuer(self) -> str:
        return self.resources.settings.oauth_issuer

    def provider(self, storage: MemoryTokens, consent: ConsentBrowser) -> OAuthClientProvider:
        metadata = OAuthClientMetadata.model_validate(
            {
                "client_name": "Motionile flow test",
                "redirect_uris": [REDIRECT_URI],
                "token_endpoint_auth_method": "none",
                "grant_types": ["authorization_code", "refresh_token"],
                "scope": " ".join(REQUESTED),
            }
        )
        return OAuthClientProvider(
            server_url=self.mcp_endpoint,
            client_metadata=metadata,
            storage=storage,
            redirect_handler=consent.open,
            callback_handler=consent.callback,
        )

    async def mcp_post(self, token: str, body: dict[str, Any]) -> httpx.Response:
        async with httpx.AsyncClient(timeout=30.0) as http:
            return await http.post(
                self.mcp_endpoint,
                json=body,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"},
            )

    async def token(self, data: dict[str, str]) -> httpx.Response:
        async with httpx.AsyncClient(base_url=self.api_url, timeout=30.0) as http:
            return await http.post("/v1/oauth/token", data=data)

    async def revoke(self, data: dict[str, str]) -> httpx.Response:
        async with httpx.AsyncClient(base_url=self.api_url, timeout=30.0) as http:
            return await http.post("/v1/oauth/revoke", data=data)


@asynccontextmanager
async def connected(provider: OAuthClientProvider, endpoint: str) -> AsyncGenerator[Client]:
    async with (
        httpx2.AsyncClient(auth=provider, timeout=30.0) as http_client,
        Client(streamable_http_client(endpoint, http_client=http_client), mode=MODERN) as client,
    ):
        yield client


def list_call(identifier: int = 1) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": identifier, "method": "tools/list", "params": {}}


def tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


async def sign_up(browser: httpx.AsyncClient, email: str) -> None:
    registered = await browser.post(
        "/v1/auth/register", json={"name": "Flow", "email": email, "password": PASSPHRASE, **CONSENT}
    )
    assert registered.status_code == 202, registered.text
    messages = (await browser.get(f"/v1/_test/inbox/{email}")).json()["messages"]
    code = next(str(message["code"]) for message in messages if message.get("code"))
    verified = await browser.post("/v1/auth/verify", json={"code": code})
    assert verified.status_code == 200, verified.text


async def purge(resources: Resources) -> None:
    async with resources.database.transaction() as session:
        await session.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        await session.execute(text("DELETE FROM audit_log WHERE action LIKE 'auth.%' OR action LIKE 'integrations.%'"))
        await session.execute(text("DELETE FROM users"))
        await session.execute(text("DELETE FROM mcp_clients"))


@pytest.fixture
async def stack(settings: Settings, resources: Resources, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Stack]:
    del resources
    api_port, mcp_port = free_port(), free_port()
    configured = flow_settings(settings, api_port, mcp_port)
    built = build_resources(configured, application_name="motionile-mcp-oauth-flow")
    built.rate_limiter.enabled = False
    clock = FrozenClock(built.clock.now())
    built.clock = clock
    inbox = FakeDelivery(built.redis_store)

    def enqueue(fake_resources: Resources, session: AsyncSession, message: Notification) -> None:
        del fake_resources

        async def deliver() -> None:
            await inbox.record(message)

        after_commit(session, deliver)

    monkeypatch.setattr(auth_module, "enqueue_notification", enqueue)
    api_app = create_api_app(configured, resources=built)
    mcp_app = create_mcp_app(configured, resources=built)
    try:
        async with (
            serving(api_app, api_port),
            serving(mcp_app, mcp_port),
            httpx.AsyncClient(
                transport=ASGITransport(app=api_app),
                base_url=BROWSER_BASE,
                headers={"Origin": BROWSER_ORIGIN, "X-Turnstile-Token": "test-pass"},
            ) as browser,
        ):
            yield Stack(
                resources=built,
                clock=clock,
                api_url=f"http://{LOOPBACK}:{api_port}",
                mcp_endpoint=configured.mcp.resource_url,
                browser=browser,
            )
    finally:
        await purge(built)
        await built.aclose()


def approved_tools() -> set[str]:
    return {name for name, scopes in TOOL_SCOPES.items() if set(scopes) <= set(APPROVED)}


@pytest.mark.slow
async def test_the_sdk_client_connects_through_discovery_registration_consent_and_refresh(stack: Stack) -> None:
    await sign_up(stack.browser, "mcp-flow@example.com")
    storage = MemoryTokens()
    consent = ConsentBrowser(stack.browser, APPROVED, DAILY_LIMIT)
    provider = stack.provider(storage, consent)

    async with connected(provider, stack.mcp_endpoint) as client:
        listed = await client.list_tools()
        balance = await client.call_tool("get_credits", {})

    (authorize,) = consent.authorize_queries
    assert authorize["code_challenge_method"] == "S256"
    assert authorize["response_type"] == "code"
    assert authorize["resource"] == stack.mcp_endpoint
    assert set(authorize["scope"].split()) == {*REQUESTED, OFFLINE_ACCESS}
    assert consent.requested_scopes == list(canonical_scopes(REQUESTED))
    assert storage.client is not None
    assert storage.tokens is not None
    assert storage.tokens.scope is not None
    assert set(storage.tokens.scope.split()) == set(APPROVED)
    assert {tool.name for tool in listed.tools} == approved_tools()
    assert "create_video" not in {tool.name for tool in listed.tools}
    assert not balance.is_error
    assert balance.structured_content is not None
    assert balance.structured_content["dailyLimit"]["limit"] == DAILY_LIMIT

    step_up = await stack.mcp_post(
        storage.access_token,
        tool_call("create_video", {"query": "How does TLS work?", "options": {"durationSeconds": 30}}),
    )
    assert step_up.status_code == 403
    assert 'error="insufficient_scope"' in step_up.headers["www-authenticate"]
    assert f'scope="{VIDEOS_CREATE}"' in step_up.headers["www-authenticate"]

    first_access, first_refresh = storage.access_token, storage.refresh_token
    provider.context.token_expiry_time = time.time() - 1
    async with connected(provider, stack.mcp_endpoint) as client:
        relisted = await client.list_tools()

    assert {tool.name for tool in relisted.tools} == approved_tools()
    assert storage.refresh_token != first_refresh
    assert storage.access_token != first_access
    assert len(consent.authorize_queries) == 1

    stack.clock.advance(REUSE_AFTER_GRACE)
    reused = await stack.token(
        {"grant_type": "refresh_token", "refresh_token": first_refresh, "client_id": storage.client_id}
    )
    assert reused.status_code == 400
    assert reused.json()["error"] == "invalid_grant"
    after_reuse = await stack.mcp_post(storage.access_token, list_call())
    assert after_reuse.status_code == 401
    grants = await stack.browser.get("/v1/integrations/grants")
    assert grants.json()["items"] == []


@pytest.mark.slow
async def test_revocation_and_audience_separation(stack: Stack) -> None:
    await sign_up(stack.browser, "mcp-revoke@example.com")
    storage = MemoryTokens()
    consent = ConsentBrowser(stack.browser, APPROVED, DAILY_LIMIT)

    async with connected(stack.provider(storage, consent), stack.mcp_endpoint) as client:
        await client.list_tools()

    api_session_token = stack.browser.cookies.get(ACCESS_COOKIE)
    assert api_session_token is not None
    api_token_on_mcp = await stack.mcp_post(api_session_token, list_call())
    assert api_token_on_mcp.status_code == 401
    assert "resource_metadata=" in api_token_on_mcp.headers["www-authenticate"]
    with pytest.raises(UnauthorizedError):
        await AuthRuntime(stack.resources).tokens.verify(storage.access_token)

    live = await stack.mcp_post(storage.access_token, list_call())
    assert live.status_code == 200
    revoked_access = await stack.revoke({"token": storage.access_token, "client_id": storage.client_id})
    assert revoked_access.status_code == 200
    denied = await stack.mcp_post(storage.access_token, list_call())
    assert denied.status_code == 401

    revoked_refresh = await stack.revoke({"token": storage.refresh_token, "client_id": storage.client_id})
    assert revoked_refresh.status_code == 200
    refresh = await stack.token(
        {"grant_type": "refresh_token", "refresh_token": storage.refresh_token, "client_id": storage.client_id}
    )
    assert refresh.status_code == 400
    assert refresh.json()["error"] == "invalid_grant"
    grants = await stack.browser.get("/v1/integrations/grants")
    assert grants.json()["items"] == []


@pytest.mark.slow
async def test_metadata_documents_describe_the_flow_the_client_used(stack: Stack) -> None:
    async with httpx.AsyncClient(timeout=30.0) as http:
        authorization = (await http.get(f"{stack.api_url}/.well-known/oauth-authorization-server")).json()
        resource_origin = stack.mcp_endpoint.removesuffix("/mcp")
        protected = (await http.get(f"{resource_origin}/.well-known/oauth-protected-resource/mcp")).json()

    assert authorization["issuer"] == stack.issuer
    assert authorization["code_challenge_methods_supported"] == ["S256"]
    assert authorization["response_types_supported"] == ["code"]
    assert authorization["client_id_metadata_document_supported"] is True
    assert authorization["registration_endpoint"] == f"{stack.issuer}/v1/oauth/register"
    assert authorization["revocation_endpoint"] == f"{stack.issuer}/v1/oauth/revoke"
    assert protected["resource"] == stack.mcp_endpoint
    assert protected["authorization_servers"] == [stack.issuer]
