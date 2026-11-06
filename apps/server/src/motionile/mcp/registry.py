import json
import time
import types
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Final, TypeAliasType, Union, cast, get_args, get_origin

import structlog
from mcp_types import CallToolResult, ContentBlock, ElicitResult, ResourceLink, TextContent, Tool, ToolAnnotations
from pydantic import BaseModel, ValidationError

from motionile.core.errors import AppError
from motionile.mcp.context import ClientProfile, NeedsInput, Runtime, ToolContext
from motionile.mcp.errors import (
    DailyLimitReachedError,
    ToolFailed,
    ToolFailure,
    app_error_failure,
    validation_failure,
)
from motionile.mcp.models.common import UNTRUSTED, ToolInput, ToolOutput
from motionile.mcp.principal import McpPrincipal
from motionile.mcp.scopes import TOOL_SCOPES
from motionile.mcp.ui.resources import tool_ui_meta

READ_POLICY: Final = "mcp.read"
SUBMIT_POLICY: Final = "mcp.submit"
MAX_RESULT_CHARS: Final = 120_000
INTERNAL_FAILURE: Final = ToolFailure(
    code="internal_error",
    message="Motionile could not complete this request. Try again later and quote the request ID.",
)

UNION_ORIGINS: Final[frozenset[object]] = frozenset({Union, types.UnionType})
SEQUENCE_ORIGINS: Final[frozenset[object]] = frozenset({list, tuple})

logger = structlog.get_logger(__name__)


def unwrapped(annotation: object) -> object:
    while isinstance(annotation, TypeAliasType):
        annotation = annotation.__value__
    return annotation


def composite_texts(value: object, origin: object, arguments: tuple[object, ...]) -> list[str]:
    if origin is Annotated:
        if UNTRUSTED in arguments[1:] and isinstance(value, str):
            return [value]
        return annotation_texts(value, arguments[0])
    if origin in UNION_ORIGINS:
        for argument in arguments:
            found = annotation_texts(value, argument)
            if found:
                return found
        return []
    if origin in SEQUENCE_ORIGINS and isinstance(value, list | tuple) and arguments:
        items = cast("Sequence[object]", value)
        return [text for item in items for text in annotation_texts(item, arguments[0])]
    return []


def annotation_texts(value: object, annotation: object) -> list[str]:
    if value is None:
        return []
    resolved = unwrapped(annotation)
    origin = get_origin(resolved)
    if origin is not None:
        return composite_texts(value, origin, get_args(resolved))
    return marked_texts(value) if isinstance(value, BaseModel) else []


def marked_texts(model: BaseModel) -> list[str]:
    texts: list[str] = []
    for name, info in type(model).model_fields.items():
        value: object = getattr(model, name)
        if UNTRUSTED in info.metadata and isinstance(value, str):
            texts.append(value)
        else:
            texts.extend(annotation_texts(value, info.annotation))
    return [text for text in texts if text.strip()]


@dataclass(frozen=True)
class LinkSpec:
    uri: str
    name: str
    description: str | None = None
    mime_type: str | None = None


def no_links(_: Any) -> list[LinkSpec]:
    return []


def no_target(_: Any) -> tuple[str, str] | None:
    return None


@dataclass(frozen=True, kw_only=True)
class ToolSpec[InputT: ToolInput, OutputT: ToolOutput]:
    name: str
    title: str
    description: str
    input_model: type[InputT]
    output_model: type[OutputT]
    handler: Callable[[ToolContext, InputT], Awaitable[OutputT | NeedsInput]]
    summarize: Callable[[OutputT], str]
    read_only: bool
    destructive: bool
    idempotent: bool
    open_world: bool
    links: Callable[[OutputT], list[LinkSpec]] = no_links
    audit_target: Callable[[InputT], tuple[str, str] | None] = no_target
    rate_policies: tuple[str, ...] = (READ_POLICY,)
    ui_resource: str | None = None
    confirmable: bool = False
    screened_texts: Callable[[InputT], list[str]] = marked_texts

    @property
    def scopes(self) -> tuple[str, ...]:
        return TOOL_SCOPES[self.name]

    def definition(self) -> Tool:
        return Tool(
            name=self.name,
            title=self.title,
            description=self.description,
            input_schema=json_schema(self.input_model, "validation"),
            output_schema=json_schema(self.output_model, "serialization"),
            annotations=ToolAnnotations(
                title=self.title,
                read_only_hint=self.read_only,
                destructive_hint=self.destructive,
                idempotent_hint=self.idempotent,
                open_world_hint=self.open_world,
            ),
            _meta=tool_ui_meta(self.ui_resource) if self.ui_resource is not None else None,
        )


type AnyTool = ToolSpec[Any, Any]


def json_schema(model: type[BaseModel], mode: Any) -> dict[str, Any]:
    schema = model.model_json_schema(by_alias=True, mode=mode)
    schema.setdefault("type", "object")
    schema.setdefault("additionalProperties", False)
    return schema


def failure_result(failure: ToolFailure, request_id: str) -> CallToolResult:
    lines = [failure.message]
    if failure.next_step is not None:
        lines.append(f"Next step: {failure.next_step}")
    return CallToolResult(
        content=[TextContent(type="text", text="\n".join(lines))],
        structured_content=failure.content(request_id),
        is_error=True,
    )


def success_result(spec: AnyTool, output: ToolOutput) -> CallToolResult:
    structured = output.model_dump(mode="json", by_alias=True)
    serialized = json.dumps(structured, separators=(",", ":"), ensure_ascii=False)
    content: list[ContentBlock] = [TextContent(type="text", text=spec.summarize(output))]
    if len(serialized) <= MAX_RESULT_CHARS:
        content.append(TextContent(type="text", text=serialized))
    content.extend(
        ResourceLink(
            type="resource_link", uri=link.uri, name=link.name, description=link.description, mime_type=link.mime_type
        )
        for link in spec.links(output)
    )
    return CallToolResult(content=content, structured_content=structured)


@dataclass(frozen=True)
class CallOutcome:
    result: CallToolResult | NeedsInput
    outcome: str


@dataclass
class ToolRegistry:
    tools: Sequence[AnyTool]
    _by_name: dict[str, AnyTool] = field(init=False)

    def __post_init__(self) -> None:
        self._by_name = {}
        for spec in self.tools:
            if spec.name not in TOOL_SCOPES:
                raise ValueError(f"tool {spec.name!r} has no scope")
            if spec.name in self._by_name:
                raise ValueError(f"tool {spec.name!r} is registered twice")
            self._by_name[spec.name] = spec

    def extended(self, extra: Iterable[AnyTool]) -> "ToolRegistry":
        return ToolRegistry([*self.tools, *extra])

    def get(self, name: str) -> AnyTool | None:
        return self._by_name.get(name)

    def visible(self, principal: McpPrincipal) -> list[AnyTool]:
        return [spec for spec in self.tools if principal.allows(spec.scopes)]

    def definitions(self, principal: McpPrincipal) -> list[Tool]:
        return [spec.definition() for spec in self.visible(principal)]

    async def call(  # noqa: PLR0913
        self,
        spec: AnyTool,
        arguments: Mapping[str, Any] | None,
        *,
        principal: McpPrincipal,
        client: ClientProfile,
        runtime: Runtime,
        request_id: str,
        responses: Mapping[str, ElicitResult] | None = None,
        request_state: str | None = None,
        confirmed: bool = False,
    ) -> CallToolResult | NeedsInput:
        started = time.perf_counter()
        outcome = await self._run(
            spec,
            dict(arguments or {}),
            ToolContext(
                tool=spec.name,
                principal=principal,
                request_id=request_id,
                client=client,
                runtime=runtime,
                responses=responses,
                request_state=request_state,
                confirmed=confirmed,
            ),
        )
        runtime.metrics.tool_call(spec.name, outcome.outcome)
        logger.info(
            "mcp.tool_call",
            tool=spec.name,
            outcome=outcome.outcome,
            request_id=request_id,
            protocol_version=client.protocol_version,
            duration_ms=round((time.perf_counter() - started) * 1000),
            **principal.log_fields(),
        )
        return outcome.result

    @staticmethod
    async def _throttled(spec: AnyTool, base: ToolContext) -> ToolFailure | None:
        for policy in spec.rate_policies:
            retry_after = await base.runtime.throttle.retry_after(policy, base.principal)
            if retry_after is not None:
                return ToolFailure(
                    code="rate_limited",
                    message=f"Too many {spec.name} calls. Wait {retry_after} seconds before trying again.",
                    reason=policy,
                    details={"retryAfterSeconds": retry_after},
                )
        return None

    async def _run(self, spec: AnyTool, arguments: dict[str, Any], base: ToolContext) -> CallOutcome:
        limited = await self._throttled(spec, base)
        if limited is not None:
            return CallOutcome(failure_result(limited, base.request_id), "rate_limited")
        try:
            parsed = spec.input_model.model_validate(arguments)
        except ValidationError as error:
            return CallOutcome(failure_result(validation_failure(error), base.request_id), "validation_failed")
        ctx = ToolContext(
            tool=base.tool,
            principal=base.principal,
            request_id=base.request_id,
            client=base.client,
            runtime=base.runtime,
            raw_arguments=parsed.model_dump(mode="json", by_alias=True),
            responses=base.responses,
            request_state=base.request_state,
            confirmed=base.confirmed,
        )
        return await self._invoke(spec, ctx, parsed)

    async def _invoke(self, spec: AnyTool, ctx: ToolContext, parsed: ToolInput) -> CallOutcome:
        try:
            texts = spec.screened_texts(parsed)
            if texts:
                await ctx.runtime.screen.screen(ctx.principal, texts)
            output = await spec.handler(ctx, parsed)
        except ToolFailed as failed:
            return CallOutcome(failure_result(failed.failure, ctx.request_id), failed.failure.code)
        except AppError as error:
            failure = app_error_failure(error, billing_url=ctx.runtime.links.credits)
            return CallOutcome(failure_result(failure, ctx.request_id), failure.code)
        except DailyLimitReachedError as error:
            failure = ToolFailure(
                code="limit_exceeded",
                message=f"This connection may spend only {error.remaining} more credits today. Nothing was reserved.",
                next_step=ctx.runtime.links.integrations,
                reason="daily_limit_exceeded",
                details={"remaining": error.remaining},
            )
            return CallOutcome(failure_result(failure, ctx.request_id), failure.code)
        except Exception:
            logger.exception("mcp.tool_failed", tool=spec.name, request_id=ctx.request_id)
            return CallOutcome(failure_result(INTERNAL_FAILURE, ctx.request_id), "internal_error")
        if isinstance(output, NeedsInput):
            return CallOutcome(output, "input_required")
        if not spec.read_only:
            await self._audit(spec, ctx, parsed)
        return CallOutcome(success_result(spec, output), "ok")

    async def _audit(self, spec: AnyTool, ctx: ToolContext, parsed: ToolInput) -> None:
        try:
            await ctx.runtime.audit.record(
                ctx.principal,
                f"mcp.{spec.name}",
                spec.audit_target(parsed),
                {"requestId": ctx.request_id, "confirmed": int(ctx.confirmed)},
            )
        except Exception:
            logger.exception("mcp.audit_failed", tool=spec.name, request_id=ctx.request_id)
