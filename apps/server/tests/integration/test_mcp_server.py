import asyncio
import socket
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

import httpx
import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import text

from motionile.core.config import McpSettings, Settings
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.core.security.reauthentication import RecentAuthentications
from motionile.entrypoints.mcp import create_app
from motionile.mcp.scopes import CATALOG_READ, SCOPES
from motionile.modules.integrations import integrations_service_for
from motionile.modules.integrations.schemas import ApiKeyCreateRequest

LOOPBACK = "127.0.0.1"
STARTUP_POLLS = 400
STARTUP_POLL_SECONDS = 0.05


@dataclass(frozen=True)
class RunningServer:
    base_url: str

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}/mcp"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((LOOPBACK, 0))
        return int(probe.getsockname()[1])


def mcp_settings(settings: Settings, port: int) -> Settings:
    return settings.model_copy(
        update={
            "mcp": McpSettings(
                resource_url=f"http://{LOOPBACK}:{port}/mcp",
                allowed_hosts=(f"{LOOPBACK}:*",),
                request_state_keys=(),
            )
        }
    )


@asynccontextmanager
async def serving(settings: Settings, resources: Resources) -> AsyncGenerator[RunningServer]:
    port = free_port()
    app = create_app(mcp_settings(settings, port), resources=resources)
    server = uvicorn.Server(uvicorn.Config(app, host=LOOPBACK, port=port, log_level="warning", lifespan="on"))
    task = asyncio.create_task(server.serve())
    for _ in range(STARTUP_POLLS):
        if server.started:
            break
        await asyncio.sleep(STARTUP_POLL_SECONDS)
    assert server.started
    try:
        yield RunningServer(f"http://{LOOPBACK}:{port}")
    finally:
        server.should_exit = True
        await task


async def make_user(resources: Resources) -> UUID:
    user_id = new_id()
    async with resources.database.transaction() as session:
        await session.execute(
            text("INSERT INTO users (id, name, status) VALUES (:id, 'MCP test', 'active')"), {"id": user_id}
        )
    return user_id


async def api_key(resources: Resources, user_id: UUID, scopes: list[str]) -> str:
    family_id = new_id()
    await RecentAuthentications(resources.redis_store, resources.clock).record(family_id, "sign_in")
    created = await integrations_service_for(resources).create_api_key(
        user_id, ApiKeyCreateRequest.model_validate({"name": "mcp test", "scopes": scopes}), family_id=family_id
    )
    return created.key


@asynccontextmanager
async def mcp_client(endpoint: str, token: str, mode: str) -> AsyncGenerator[Client]:
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=30.0) as http_client,
        Client(streamable_http_client(endpoint, http_client=http_client), mode=mode) as client,
    ):
        yield client


@pytest.mark.slow
async def test_an_unauthenticated_request_gets_a_challenge_pointing_at_the_metadata(
    settings: Settings, resources: Resources
) -> None:
    async with serving(settings, resources) as running, httpx.AsyncClient(base_url=running.base_url) as http:
        response = await http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        metadata = await http.get("/.well-known/oauth-protected-resource/mcp")
        root = await http.get("/.well-known/oauth-protected-resource")

    assert response.status_code == 401
    challenge = response.headers["www-authenticate"]
    assert 'error="invalid_token"' in challenge
    assert f'resource_metadata="{running.base_url}/.well-known/oauth-protected-resource/mcp"' in challenge
    assert metadata.json() == root.json()
    assert metadata.json()["resource"] == running.endpoint
    assert metadata.json()["authorization_servers"] == [settings.oauth_issuer]
    assert metadata.json()["scopes_supported"] == list(SCOPES)


@pytest.mark.slow
@pytest.mark.parametrize("mode", ["2026-07-28", "legacy"])
async def test_an_api_key_lists_only_the_tools_its_scopes_allow(
    settings: Settings, resources: Resources, mode: str
) -> None:
    user_id = await make_user(resources)
    key = await api_key(resources, user_id, [CATALOG_READ])
    async with serving(settings, resources) as running, mcp_client(running.endpoint, key, mode) as client:
        listed = await client.list_tools()
        categories = await client.call_tool("list_categories", {})

    assert {tool.name for tool in listed.tools} == {"list_categories", "search_topics", "get_topic"}
    assert not categories.is_error


@pytest.mark.slow
async def test_a_tool_beyond_the_key_scopes_gets_a_403_step_up(settings: Settings, resources: Resources) -> None:
    user_id = await make_user(resources)
    key = await api_key(resources, user_id, [CATALOG_READ])
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "delete_video", "arguments": {"videoId": str(new_id())}},
    }
    async with serving(settings, resources) as running, httpx.AsyncClient(base_url=running.base_url) as http:
        response = await http.post(
            "/mcp",
            json=body,
            headers={"Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream"},
        )

    assert response.status_code == 403
    challenge = response.headers["www-authenticate"]
    assert 'error="insufficient_scope"' in challenge
    assert 'scope="videos:manage"' in challenge


@pytest.mark.slow
async def test_an_api_access_token_is_not_an_mcp_token(settings: Settings, resources: Resources) -> None:
    async with serving(settings, resources) as running, httpx.AsyncClient(base_url=running.base_url) as http:
        response = await http.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            headers={"Authorization": "Bearer eyJhbGciOiJFZERTQSJ9.e30.c2ln"},
        )

    assert response.status_code == 401
