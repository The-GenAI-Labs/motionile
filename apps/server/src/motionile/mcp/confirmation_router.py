from typing import Annotated, Final, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request, Response, status
from mcp_types import TextContent
from pydantic import JsonValue

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import ForbiddenError, NotFoundError, UnauthorizedError, problem_responses, request_id_of
from motionile.core.ids import new_id
from motionile.core.ratelimit.limiter import rate_limit
from motionile.core.schemas import ResponseModel
from motionile.mcp.authz import log_scope_denied, mcp_route
from motionile.mcp.backend.wiring import runtime_for
from motionile.mcp.confirmations import PendingAction, PendingActions
from motionile.mcp.context import ClientProfile, NeedsInput
from motionile.mcp.tools import tool_registry
from motionile.modules.auth import CurrentPrincipalDep, enforce_csrf

WEB_PROTOCOL: Final = "web"
LINK_ID_PATTERN: Final = r"^[A-Za-z0-9_-]{16,128}$"

type ConfirmationToken = Annotated[str, Path(min_length=16, max_length=128, pattern=LINK_ID_PATTERN)]


class PendingConfirmationView(ResponseModel):
    tool: str
    title: str
    message: str
    client_name: str | None
    expires_at: str


class ConfirmationResultView(ResponseModel):
    tool: str
    status: Literal["done", "failed"]
    message: str
    error_code: str | None = None
    result: dict[str, JsonValue] | None = None


class ConfirmationNotFoundError(NotFoundError):
    default_code = "mcp_confirmation_not_found"
    title = "Confirmation not found or expired"


class ConfirmationScopeError(ForbiddenError):
    default_code = "mcp_confirmation_scope_missing"
    title = "The connection no longer allows this action"


mcp_confirmations_router = APIRouter(
    prefix="/mcp-confirmations",
    tags=["mcp-confirmations"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED, status.HTTP_404_NOT_FOUND),
)


def current_user(principal: CurrentPrincipalDep) -> UUID:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return principal.user_id


CurrentUserDep = Annotated[UUID, Depends(current_user)]


def pending_view(pending: PendingAction) -> PendingConfirmationView:
    return PendingConfirmationView(
        tool=pending.tool,
        title=pending.title,
        message=pending.message,
        client_name=pending.principal.client_name,
        expires_at=pending.expires_at,
    )


@mcp_confirmations_router.get(
    "/{token}",
    response_model=PendingConfirmationView,
    status_code=status.HTTP_200_OK,
    summary="Describe an action an assistant asked you to confirm",
)
async def get_mcp_confirmation(
    token: ConfirmationToken, user_id: CurrentUserDep, resources: ResourcesDep
) -> PendingConfirmationView:
    pending = await PendingActions(runtime_for(resources).store).peek(token, user_id)
    if pending is None:
        raise ConfirmationNotFoundError
    return pending_view(pending)


@mcp_confirmations_router.post(
    "/{token}",
    response_model=ConfirmationResultView,
    status_code=status.HTTP_200_OK,
    summary="Confirm and run an action an assistant asked for; the link works once",
    responses=problem_responses(status.HTTP_403_FORBIDDEN),
)
async def confirm_mcp_action(
    token: ConfirmationToken, user_id: CurrentUserDep, resources: ResourcesDep, request: Request
) -> ConfirmationResultView:
    runtime = runtime_for(resources)
    pending = await PendingActions(runtime.store).take(token, user_id)
    if pending is None:
        raise ConfirmationNotFoundError
    spec = tool_registry().get(pending.tool)
    if spec is None or not spec.confirmable:
        raise ConfirmationNotFoundError
    if not pending.principal.allows(spec.scopes):
        log_scope_denied(
            pending.principal,
            route=mcp_route("confirmation", spec.name),
            required=spec.scopes,
            request_id=request_id_of(request),
        )
        raise ConfirmationScopeError
    result = await tool_registry().call(
        spec,
        pending.arguments,
        principal=pending.principal,
        client=ClientProfile(WEB_PROTOCOL),
        runtime=runtime,
        request_id=request_id_of(request) or new_id().hex,
        confirmed=True,
    )
    if isinstance(result, NeedsInput):
        raise ConfirmationNotFoundError
    text = next((block.text for block in result.content if isinstance(block, TextContent)), "")
    structured: object = result.structured_content
    payload = cast("dict[str, JsonValue]", structured) if isinstance(structured, dict) else None
    if result.is_error:
        code = payload.get("code") if payload is not None else None
        return ConfirmationResultView(
            tool=pending.tool, status="failed", message=text, error_code=code if isinstance(code, str) else None
        )
    return ConfirmationResultView(tool=pending.tool, status="done", message=text, result=payload)


@mcp_confirmations_router.post(
    "/{token}/decline",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Decline an action an assistant asked you to confirm; nothing happens",
)
async def decline_mcp_action(token: ConfirmationToken, user_id: CurrentUserDep, resources: ResourcesDep) -> Response:
    if await PendingActions(runtime_for(resources).store).take(token, user_id) is None:
        raise ConfirmationNotFoundError
    return Response(status_code=status.HTTP_204_NO_CONTENT)
