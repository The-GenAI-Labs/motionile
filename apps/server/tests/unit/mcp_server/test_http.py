import json
from typing import Any

import httpx
from fastapi import FastAPI
from starlette.types import Receive, Scope, Send
from structlog.testing import capture_logs
from tests.fakes.mcp import GRANT_ID, USER_ID, FakeAuthenticator, principal

from motionile.mcp.http import McpAuthMiddleware, ProtectedResource, protected_resource_router
from motionile.mcp.principal import PRINCIPAL_SCOPE_KEY
from motionile.mcp.scopes import CATALOG_READ, SCOPES, VIDEOS_MANAGE

RESOURCE = ProtectedResource(
    resource_url="https://mcp.motionile.test/mcp",
    issuer="https://api.motionile.test",
    documentation_url="https://app.motionile.test/integrations/mcp",
)
PRM_URL = "https://mcp.motionile.test/.well-known/oauth-protected-resource/mcp"
MAX_BODY = 1024


class Downstream:
    def __init__(self) -> None:
        self.seen: list[tuple[object, bytes]] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        message = await receive()
        self.seen.append((scope.get(PRINCIPAL_SCOPE_KEY), message.get("body", b"")))
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": b"{}"})


def client_for(downstream: Downstream) -> httpx.AsyncClient:
    authenticator = FakeAuthenticator({"good": principal(CATALOG_READ), "full": principal(*SCOPES)})
    app = McpAuthMiddleware(downstream, authenticator=authenticator, resource=RESOURCE, max_body_bytes=MAX_BODY)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://mcp.motionile.test")


def call(name: str, request_id: int = 1) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": {"name": name, "arguments": {}}}


async def test_a_request_without_a_token_gets_a_401_challenge() -> None:
    async with client_for(Downstream()) as client:
        response = await client.post("/mcp", json=call("list_categories"))

    assert response.status_code == 401
    challenge = response.headers["www-authenticate"]
    assert challenge.startswith('Bearer error="invalid_token"')
    assert f'resource_metadata="{PRM_URL}"' in challenge
    assert 'scope="catalog:read skills:read videos:read credits:read"' in challenge


async def test_an_invalid_token_gets_a_401_and_never_a_tool_result() -> None:
    downstream = Downstream()
    async with client_for(downstream) as client:
        response = await client.post("/mcp", json=call("list_categories"), headers={"Authorization": "Bearer nope"})

    assert response.status_code == 401
    assert downstream.seen == []


async def test_a_token_in_the_query_string_is_ignored() -> None:
    async with client_for(Downstream()) as client:
        response = await client.post("/mcp?access_token=good", json=call("list_categories"))

    assert response.status_code == 401


async def test_a_tool_beyond_the_grant_gets_a_403_with_every_needed_scope() -> None:
    async with client_for(Downstream()) as client:
        response = await client.post("/mcp", json=call("delete_video"), headers={"Authorization": "Bearer good"})

    assert response.status_code == 403
    challenge = response.headers["www-authenticate"]
    assert 'error="insufficient_scope"' in challenge
    assert f'scope="{VIDEOS_MANAGE}"' in challenge


async def test_a_tool_beyond_the_grant_is_logged_as_an_authorization_denial() -> None:
    with capture_logs() as logs:
        async with client_for(Downstream()) as client:
            await client.post("/mcp", json=call("delete_video"), headers={"Authorization": "Bearer good"})

    denials = [entry for entry in logs if entry["event"] == "authz.denied"]
    assert denials == [
        {
            "event": "authz.denied",
            "log_level": "warning",
            "reason": "insufficient_scope",
            "route": "mcp tools/call delete_video",
            "principal_kind": "grant",
            "user_id": str(USER_ID),
            "scopes": [VIDEOS_MANAGE],
            "missing_scopes": [VIDEOS_MANAGE],
            "client_id": "https://claude.ai/oauth/mcp-oauth-client-metadata",
            "grant_id": str(GRANT_ID),
        }
    ]
    assert "good" not in json.dumps(denials)


async def test_an_allowed_call_logs_no_denial() -> None:
    with capture_logs() as logs:
        async with client_for(Downstream()) as client:
            await client.post("/mcp", json=call("list_categories"), headers={"Authorization": "Bearer good"})

    assert not [entry for entry in logs if entry["event"] == "authz.denied"]


async def test_a_resource_beyond_the_grant_gets_a_403() -> None:
    uri = "motionile://videos/0199eb00-0000-7000-8000-0000000000c1"
    body = {"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": uri}}
    async with client_for(Downstream()) as client:
        response = await client.post("/mcp", json=body, headers={"Authorization": "Bearer good"})

    assert response.status_code == 403


async def test_a_header_body_mismatch_is_rejected() -> None:
    async with client_for(Downstream()) as client:
        response = await client.post(
            "/mcp",
            json=call("list_categories", 7),
            headers={"Authorization": "Bearer full", "Mcp-Method": "tools/call", "Mcp-Name": "delete_video"},
        )

    assert response.status_code == 400
    assert response.json() == {
        "jsonrpc": "2.0",
        "id": 7,
        "error": {"code": -32020, "message": "Mcp-Method or Mcp-Name does not match the body"},
    }


async def test_an_oversized_body_is_rejected() -> None:
    async with client_for(Downstream()) as client:
        response = await client.post("/mcp", content=b"x" * (MAX_BODY + 1), headers={"Authorization": "Bearer full"})

    assert response.status_code == 413


async def test_an_allowed_call_reaches_the_server_with_the_principal_and_body() -> None:
    downstream = Downstream()
    payload = call("list_categories")
    async with client_for(downstream) as client:
        response = await client.post(
            "/mcp",
            json=payload,
            headers={"Authorization": "Bearer good", "Mcp-Method": "tools/call", "Mcp-Name": "list_categories"},
        )

    assert response.status_code == 200
    seen_principal, body = downstream.seen[0]
    assert seen_principal == principal(CATALOG_READ)
    assert json.loads(body) == payload


async def test_paths_outside_the_endpoint_pass_through_untouched() -> None:
    downstream = Downstream()
    async with client_for(downstream) as client:
        response = await client.get("/other")

    assert response.status_code == 200
    assert downstream.seen == [(None, b"")]


async def test_the_protected_resource_metadata_is_served_at_both_paths() -> None:
    app = FastAPI()
    app.include_router(protected_resource_router(RESOURCE))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.motionile.test"
    ) as client:
        root = await client.get("/.well-known/oauth-protected-resource")
        specific = await client.get("/.well-known/oauth-protected-resource/mcp")

    assert root.json() == specific.json()
    metadata = root.json()
    assert metadata["resource"] == "https://mcp.motionile.test/mcp"
    assert metadata["authorization_servers"] == ["https://api.motionile.test"]
    assert metadata["scopes_supported"] == list(SCOPES)
    assert "offline_access" not in metadata["scopes_supported"]
    assert metadata["bearer_methods_supported"] == ["header"]
    assert metadata["resource_documentation"] == "https://app.motionile.test/integrations/mcp"
