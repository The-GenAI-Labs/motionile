import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast

from mcp.server import Server
from mcp.server.caching import CacheHint
from mcp.server.context import ServerRequestContext
from mcp.server.request_state import RequestStateBoundary, RequestStateSecurity
from mcp.server.subscriptions import ListenHandler
from mcp.shared.exceptions import MCPError
from mcp_types import (
    INVALID_PARAMS,
    CallToolRequestParams,
    CallToolResult,
    ElicitResult,
    GetPromptRequestParams,
    GetPromptResult,
    InputRequiredResult,
    ListPromptsResult,
    ListResourcesResult,
    ListResourceTemplatesResult,
    ListToolsResult,
    PaginatedRequestParams,
    ReadResourceRequestParams,
    ReadResourceResult,
)
from starlette.requests import Request

from motionile import __version__
from motionile.core.ids import new_id
from motionile.mcp.authz import log_scope_denied, mcp_route
from motionile.mcp.confirmations import STATE_TTL
from motionile.mcp.context import ClientProfile, Runtime
from motionile.mcp.ports import ListenSlots
from motionile.mcp.principal import PRINCIPAL_SCOPE_KEY, McpPrincipal
from motionile.mcp.prompts import PROMPTS, prompt_result
from motionile.mcp.registry import ToolRegistry
from motionile.mcp.resource_catalog import ResourceCatalog
from motionile.mcp.subscriptions import OwnedListenHandler, RedisSubscriptionBus, ownership

SERVER_NAME: Final = "motionile"
SERVER_TITLE: Final = "Motionile"
LIST_TTL_MS: Final = 300_000
REQUEST_STATE_KEY_BYTES: Final = 32
INSTRUCTIONS: Final = (
    "Motionile turns a topic into a narrated, animated explainer video. Two ways to create: create_video uses "
    "Motionile AI and suits almost every request; render_custom_video renders a storyboard and scenes you wrote "
    "after get_authoring_guide, validate_storyboard and validate_scenes. Always call estimate first and tell the "
    "user the credits; spending tools need maxCredits and an idempotencyKey. Long work returns an ID and "
    "pollAfterSeconds: poll get_video or get_publication. Never publish, delete or remember anything the user did "
    "not ask for; those tools ask the user to confirm."
)

type PrincipalOf = Callable[[ServerRequestContext[Any, Any]], McpPrincipal | None]


def principal_from_request(ctx: ServerRequestContext[Any, Any]) -> McpPrincipal | None:
    request: object = ctx.request
    if not isinstance(request, Request):
        return None
    principal: object = request.scope.get(PRINCIPAL_SCOPE_KEY)
    return principal if isinstance(principal, McpPrincipal) else None


def request_id_of(ctx: ServerRequestContext[Any, Any]) -> str:
    request: object = ctx.request
    if isinstance(request, Request):
        state: object = request.scope.get("state")
        value = cast("dict[str, object]", state).get("request_id") if isinstance(state, dict) else None
        if isinstance(value, str):
            return value
    return new_id().hex


def state_security(keys: Sequence[str], principal_of: PrincipalOf) -> RequestStateSecurity:
    ring: list[bytes | str] = list(keys) or [os.urandom(REQUEST_STATE_KEY_BYTES)]

    def bind(ctx: ServerRequestContext[Any, Any]) -> str | None:
        principal = principal_of(ctx)
        return f"{principal.user_id}|{principal.key}" if principal is not None else None

    return RequestStateSecurity(keys=ring, ttl=STATE_TTL.total_seconds(), bind_principal=bind)


@dataclass
class McpApplication:
    registry: ToolRegistry
    runtime: Runtime
    resources: ResourceCatalog
    bus: RedisSubscriptionBus
    principal_of: PrincipalOf = principal_from_request
    request_state_keys: Sequence[str] = ()
    listen_slots: ListenSlots | None = None

    def build(self) -> Server[Any]:
        server: Server[Any] = Server(
            SERVER_NAME,
            version=__version__,
            title=SERVER_TITLE,
            instructions=INSTRUCTIONS,
            website_url=self.runtime.links.documentation,
            cache_hints={
                "tools/list": CacheHint(ttl_ms=LIST_TTL_MS, scope="private"),
                "prompts/list": CacheHint(ttl_ms=LIST_TTL_MS, scope="public"),
                "resources/list": CacheHint(ttl_ms=LIST_TTL_MS, scope="private"),
                "resources/templates/list": CacheHint(ttl_ms=LIST_TTL_MS, scope="private"),
            },
            on_list_tools=self.list_tools,
            on_call_tool=self.call_tool,
            on_list_resources=self.list_resources,
            on_list_resource_templates=self.list_resource_templates,
            on_read_resource=self.read_resource,
            on_list_prompts=self.list_prompts,
            on_get_prompt=self.get_prompt,
            on_subscriptions_listen=OwnedListenHandler(
                ListenHandler(self.bus), self.principal_of, ownership(self.runtime.backends), self.listen_slots
            ),
        )
        server.middleware.append(
            RequestStateBoundary(
                state_security(self.request_state_keys, self.principal_of), default_audience=SERVER_NAME
            )
        )
        return server

    def _principal(self, ctx: ServerRequestContext[Any, Any]) -> McpPrincipal:
        principal = self.principal_of(ctx)
        if principal is None:
            raise MCPError(INVALID_PARAMS, "Authentication required")
        return principal

    async def list_tools(
        self, ctx: ServerRequestContext[Any, Any], params: PaginatedRequestParams | None
    ) -> ListToolsResult:
        del params
        return ListToolsResult(tools=self.registry.definitions(self._principal(ctx)))

    async def call_tool(
        self, ctx: ServerRequestContext[Any, Any], params: CallToolRequestParams
    ) -> CallToolResult | InputRequiredResult:
        principal = self._principal(ctx)
        spec = self.registry.get(params.name)
        if spec is not None and not principal.allows(spec.scopes):
            log_scope_denied(
                principal, route=mcp_route("tools/call", spec.name), required=spec.scopes, request_id=request_id_of(ctx)
            )
        if spec is None or not principal.allows(spec.scopes):
            raise MCPError(INVALID_PARAMS, f"Unknown tool: {params.name}")
        responses = {
            key: value for key, value in (params.input_responses or {}).items() if isinstance(value, ElicitResult)
        }
        result = await self.registry.call(
            spec,
            params.arguments,
            principal=principal,
            client=ClientProfile.of(ctx.protocol_version, ctx.session.client_capabilities),
            runtime=self.runtime,
            request_id=request_id_of(ctx),
            responses=responses or None,
            request_state=params.request_state,
        )
        if isinstance(result, CallToolResult):
            return result
        return InputRequiredResult(input_requests=dict(result.requests), request_state=result.state)

    async def list_resources(
        self, ctx: ServerRequestContext[Any, Any], params: PaginatedRequestParams | None
    ) -> ListResourcesResult:
        del params
        return ListResourcesResult(resources=self.resources.resources(self._principal(ctx)))

    async def list_resource_templates(
        self, ctx: ServerRequestContext[Any, Any], params: PaginatedRequestParams | None
    ) -> ListResourceTemplatesResult:
        del params
        return ListResourceTemplatesResult(resource_templates=self.resources.templates(self._principal(ctx)))

    async def read_resource(
        self, ctx: ServerRequestContext[Any, Any], params: ReadResourceRequestParams
    ) -> ReadResourceResult:
        return await self.resources.read(self._principal(ctx), str(params.uri))

    async def list_prompts(
        self, ctx: ServerRequestContext[Any, Any], params: PaginatedRequestParams | None
    ) -> ListPromptsResult:
        del params
        self._principal(ctx)
        return ListPromptsResult(prompts=[prompt.definition() for prompt in PROMPTS])

    async def get_prompt(self, ctx: ServerRequestContext[Any, Any], params: GetPromptRequestParams) -> GetPromptResult:
        self._principal(ctx)
        return prompt_result(params.name, params.arguments)
