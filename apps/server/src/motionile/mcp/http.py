import base64
import binascii
import json
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Final, cast
from urllib.parse import urlsplit

import structlog
from fastapi import APIRouter, Response
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from motionile.mcp.authz import log_scope_denied, mcp_route
from motionile.mcp.errors import BearerRejectedError
from motionile.mcp.ports import Authenticator
from motionile.mcp.principal import PRINCIPAL_SCOPE_KEY, McpPrincipal
from motionile.mcp.resource_catalog import required_scope
from motionile.mcp.scopes import DEFAULT_SCOPES, SCOPES, missing_scopes, scopes_for_tool

HEADER_MISMATCH: Final = -32020
PRM_PATH: Final = "/.well-known/oauth-protected-resource"
ENCODED_PREFIX: Final = "=?base64?"
ENCODED_SUFFIX: Final = "?="
BEARER_PREFIX: Final = "bearer "
MAX_TOKEN_CHARS: Final = 8192

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class ProtectedResource:
    resource_url: str
    issuer: str
    documentation_url: str

    @property
    def metadata_url(self) -> str:
        parts = urlsplit(self.resource_url)
        return f"{parts.scheme}://{parts.netloc}{PRM_PATH}{parts.path}"

    @property
    def endpoint_path(self) -> str:
        return urlsplit(self.resource_url).path or "/"

    def metadata(self) -> dict[str, Any]:
        return {
            "resource": self.resource_url,
            "authorization_servers": [self.issuer],
            "scopes_supported": list(SCOPES),
            "bearer_methods_supported": ["header"],
            "resource_name": "Motionile",
            "resource_documentation": self.documentation_url,
        }

    def challenge(self, *, error: str, scopes: Iterable[str], description: str) -> str:
        scope = " ".join(scopes)
        return (
            f'Bearer error="{error}", error_description="{description}", '
            f'scope="{scope}", resource_metadata="{self.metadata_url}"'
        )


def protected_resource_router(resource: ProtectedResource) -> APIRouter:
    router = APIRouter(tags=["mcp-metadata"], include_in_schema=False)

    async def metadata() -> Response:
        return Response(
            json.dumps(resource.metadata()),
            media_type="application/json",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    router.add_api_route(PRM_PATH, metadata, methods=["GET"])
    router.add_api_route(f"{PRM_PATH}{resource.endpoint_path}", metadata, methods=["GET"])
    return router


def decoded_header(value: str | None) -> str | None:
    if value is None:
        return None
    if value.startswith(ENCODED_PREFIX) and value.endswith(ENCODED_SUFFIX):
        try:
            return base64.b64decode(value[len(ENCODED_PREFIX) : -len(ENCODED_SUFFIX)], validate=True).decode()
        except (binascii.Error, UnicodeDecodeError):
            return None
    return value


def bearer_token(headers: Headers) -> str | None:
    value = headers.get("authorization")
    if value is None or not value.lower().startswith(BEARER_PREFIX):
        return None
    token = value[len(BEARER_PREFIX) :].strip()
    return token if 0 < len(token) <= MAX_TOKEN_CHARS else None


@dataclass(frozen=True)
class RpcTarget:
    request_id: object
    method: str | None
    name: str | None


def rpc_target(body: bytes) -> RpcTarget | None:
    try:
        decoded: object = json.loads(body)
    except (ValueError, RecursionError):
        return None
    if not isinstance(decoded, dict):
        return None
    message = cast("dict[str, Any]", decoded)
    method = message.get("method")
    raw_params = message.get("params")
    params = cast("dict[str, Any]", raw_params) if isinstance(raw_params, dict) else {}
    name = params.get("name") if method in {"tools/call", "prompts/get"} else params.get("uri")
    return RpcTarget(
        request_id=message.get("id"),
        method=method if isinstance(method, str) else None,
        name=name if isinstance(name, str) else None,
    )


def required_for(target: RpcTarget) -> tuple[str, ...]:
    if target.method == "tools/call" and target.name is not None:
        return scopes_for_tool(target.name) or ()
    if target.method == "resources/read" and target.name is not None:
        scope = required_scope(target.name)
        return (scope,) if scope is not None else ()
    return ()


class McpAuthMiddleware:
    def __init__(
        self, app: ASGIApp, *, authenticator: Authenticator, resource: ProtectedResource, max_body_bytes: int
    ) -> None:
        self._app = app
        self._authenticator = authenticator
        self._resource = resource
        self._max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].rstrip("/") != self._resource.endpoint_path.rstrip("/"):
            await self._app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        token = bearer_token(headers)
        if token is None:
            await self._unauthorized(scope, receive, send, "Authentication required")
            return
        try:
            principal = await self._authenticator.authenticate(token)
        except BearerRejectedError:
            await self._unauthorized(scope, receive, send, "The access token is invalid or expired")
            return
        body = await self._read_body(receive)
        if body is None:
            await self._plain(scope, receive, send, 413, "Request body too large")
            return
        target = rpc_target(body) if body else None
        if target is not None:
            if not self._headers_match(headers, target):
                await self._rpc_error(scope, receive, send, target, "Mcp-Method or Mcp-Name does not match the body")
                return
            required = required_for(target)
            if missing_scopes(principal.scopes, required):
                self._log_denied(scope, principal, target, required)
                await self._forbidden(scope, receive, send, required)
                return
        scope[PRINCIPAL_SCOPE_KEY] = principal
        await self._app(scope, replay(body, receive), send)

    @staticmethod
    def _log_denied(scope: Scope, principal: McpPrincipal, target: RpcTarget, required: tuple[str, ...]) -> None:
        state: object = scope.get("state")
        request_id = cast("dict[str, object]", state).get("request_id") if isinstance(state, dict) else None
        log_scope_denied(
            principal,
            route=mcp_route(target.method, target.name),
            required=required,
            request_id=request_id if isinstance(request_id, str) else None,
        )

    @staticmethod
    def _headers_match(headers: Headers, target: RpcTarget) -> bool:
        method_header = decoded_header(headers.get("mcp-method"))
        if method_header is not None and method_header != target.method:
            return False
        name_header = decoded_header(headers.get("mcp-name"))
        return name_header is None or target.name is None or name_header == target.name

    async def _read_body(self, receive: Receive) -> bytes | None:
        chunks = bytearray()
        while True:
            message = await receive()
            if message["type"] != "http.request":
                return bytes(chunks)
            chunks.extend(message.get("body", b""))
            if len(chunks) > self._max_body_bytes:
                return None
            if not message.get("more_body", False):
                return bytes(chunks)

    async def _unauthorized(self, scope: Scope, receive: Receive, send: Send, description: str) -> None:
        challenge = self._resource.challenge(error="invalid_token", scopes=DEFAULT_SCOPES, description=description)
        await self._json(scope, receive, send, 401, {"error": "invalid_token"}, headers={"WWW-Authenticate": challenge})

    async def _forbidden(self, scope: Scope, receive: Receive, send: Send, required: tuple[str, ...]) -> None:
        challenge = self._resource.challenge(
            error="insufficient_scope",
            scopes=required,
            description="This operation needs more permissions",
        )
        await self._json(
            scope, receive, send, 403, {"error": "insufficient_scope"}, headers={"WWW-Authenticate": challenge}
        )

    async def _rpc_error(self, scope: Scope, receive: Receive, send: Send, target: RpcTarget, message: str) -> None:
        body = {"jsonrpc": "2.0", "id": target.request_id, "error": {"code": HEADER_MISMATCH, "message": message}}
        await self._json(scope, receive, send, 400, body, headers={})

    @staticmethod
    async def _json(  # noqa: PLR0913
        scope: Scope, receive: Receive, send: Send, status: int, body: dict[str, Any], *, headers: dict[str, str]
    ) -> None:
        response = Response(
            json.dumps(body),
            status_code=status,
            media_type="application/json",
            headers={"Cache-Control": "no-store", **headers},
        )
        await response(scope, receive, send)

    @staticmethod
    async def _plain(scope: Scope, receive: Receive, send: Send, status: int, text: str) -> None:
        await Response(text, status_code=status, media_type="text/plain")(scope, receive, send)


def replay(body: bytes, receive: Receive) -> Receive:
    queued: deque[Message] = deque([{"type": "http.request", "body": body, "more_body": False}])

    async def replayed() -> Message:
        if queued:
            return queued.popleft()
        return await receive()

    return replayed
