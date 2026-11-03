from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import RedirectResponse

from motionile.core.dependencies import CursorCodecDep, ResourcesDep, SettingsDep
from motionile.core.errors import AppError, problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.audit import context_from_request
from motionile.modules.auth import OAuthPrincipalDep, enforce_csrf
from motionile.modules.publishing.account_limits import AccountLimitsView
from motionile.modules.publishing.connection_catalog import connection_views
from motionile.modules.publishing.dependencies import AccountLimitsServiceDep, AccountsServiceDep, CurrentUserIdDep
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.factory import registry_for
from motionile.modules.publishing.oauth import result_url
from motionile.modules.publishing.schemas import (
    AccountListQuery,
    AccountPage,
    AccountView,
    ConnectWithKeyRequest,
    OAuthStartRequest,
    OAuthStartView,
    PlatformConnectionList,
    SelectionChoiceRequest,
    SelectionResultView,
    SelectionView,
)
from motionile.modules.publishing.service import CallbackOutcome

publishing_router = APIRouter(
    prefix="/publishing",
    tags=["publishing"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 422),
)
WRITE_LIMIT = [Depends(rate_limit("publishing.write"))]
OAUTH_LIMIT = [Depends(rate_limit("publishing.oauth"))]
LIMITS_LIMIT = [Depends(rate_limit("publishing.limits"))]
NO_STORE = {"Cache-Control": "no-store"}
CALLBACK_PARAMETER_CHARS = 2048
STATE_PARAMETER_CHARS = 256


@publishing_router.get(
    "/connection-forms",
    response_model=PlatformConnectionList,
    status_code=status.HTTP_200_OK,
    summary="List the platforms that can be connected and the fields an API-key platform asks for",
)
async def list_connection_forms(user_id: CurrentUserIdDep, resources: ResourcesDep) -> PlatformConnectionList:
    del user_id
    return PlatformConnectionList(items=connection_views(registry_for(resources)))


@publishing_router.get(
    "/accounts",
    response_model=AccountPage,
    status_code=status.HTTP_200_OK,
    summary="List your connected publishing accounts; credentials are never returned",
)
async def list_accounts(
    query: Annotated[AccountListQuery, Query()],
    user_id: CurrentUserIdDep,
    service: AccountsServiceDep,
    cursors: CursorCodecDep,
) -> AccountPage:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    listing = await service.list_accounts(user_id, cursor, query.limit, include_disconnected=query.include_disconnected)
    return AccountPage(
        items=listing.items,
        next_cursor=cursors.encode(listing.next_cursor) if listing.next_cursor is not None else None,
    )


@publishing_router.post(
    "/accounts",
    response_model=AccountView,
    status_code=status.HTTP_201_CREATED,
    summary="Connect an API-key platform after a read-only identity check",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409, 502, 503),
)
async def connect_account_with_key(
    body: ConnectWithKeyRequest, request: Request, user_id: CurrentUserIdDep, service: AccountsServiceDep
) -> AccountView:
    return await service.connect_with_key(user_id, body.platform, body.credentials, context_from_request(request))


@publishing_router.post(
    "/accounts/{account_id}/validate",
    response_model=AccountView,
    status_code=status.HTTP_200_OK,
    summary="Check now that the connection still works",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404, 409, 502),
)
async def validate_account(account_id: UUID, user_id: CurrentUserIdDep, service: AccountsServiceDep) -> AccountView:
    return await service.validate_account(user_id, account_id)


@publishing_router.get(
    "/accounts/{account_id}/limits",
    response_model=AccountLimitsView,
    status_code=status.HTTP_200_OK,
    summary="Read what this account may post right now, such as TikTok creator options or the Instagram quota",
    dependencies=LIMITS_LIMIT,
    responses=problem_responses(404, 409, 429, 502),
)
async def read_account_limits(
    account_id: UUID, user_id: CurrentUserIdDep, service: AccountLimitsServiceDep
) -> AccountLimitsView:
    return await service.read(user_id, account_id)


@publishing_router.delete(
    "/accounts/{account_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Disconnect an account: revoke at the platform where possible and delete the stored credentials",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404),
)
async def disconnect_account(
    account_id: UUID, request: Request, user_id: CurrentUserIdDep, service: AccountsServiceDep
) -> None:
    await service.disconnect_account(user_id, account_id, context_from_request(request))


@publishing_router.post(
    "/oauth/{platform}/start",
    response_model=OAuthStartView,
    status_code=status.HTTP_200_OK,
    summary="Start connecting an OAuth platform and get the authorization address",
    dependencies=OAUTH_LIMIT,
    responses=problem_responses(409, 503),
)
async def start_oauth_connection(
    platform: Platform, body: OAuthStartRequest, user_id: CurrentUserIdDep, service: AccountsServiceDep
) -> OAuthStartView:
    return OAuthStartView(authorization_url=await service.start_oauth(user_id, platform, body.variant))


def redirect_to_connections(web_origin: str, outcome: CallbackOutcome) -> RedirectResponse:
    parameters = {"result": outcome.result, "platform": outcome.platform.value}
    if outcome.selection_id is not None:
        parameters["selection"] = outcome.selection_id
    if outcome.code is not None:
        parameters["code"] = outcome.code
    return RedirectResponse(result_url(web_origin, **parameters), status_code=status.HTTP_302_FOUND, headers=NO_STORE)


@publishing_router.get(
    "/oauth/{platform}/callback",
    response_model=None,
    status_code=status.HTTP_302_FOUND,
    summary="Receive the platform redirect, store the connection and send the browser back to the connections page",
    dependencies=OAUTH_LIMIT,
    responses={status.HTTP_302_FOUND: {"description": "Redirect to the connections page with the result"}},
)
async def finish_oauth_connection(  # noqa: PLR0913, PLR0917
    platform: Platform,
    request: Request,
    principal: OAuthPrincipalDep,
    settings: SettingsDep,
    service: AccountsServiceDep,
    code: Annotated[str | None, Query(max_length=CALLBACK_PARAMETER_CHARS)] = None,
    state: Annotated[str | None, Query(max_length=STATE_PARAMETER_CHARS)] = None,
    error: Annotated[str | None, Query(max_length=CALLBACK_PARAMETER_CHARS)] = None,
) -> RedirectResponse:
    web_origin = settings.auth.web_origin
    if principal is None or principal.user_id is None:
        return redirect_to_connections(web_origin, CallbackOutcome("failed", platform, code="unauthenticated"))
    if error is not None:
        return redirect_to_connections(web_origin, CallbackOutcome("denied", platform))
    if code is None or state is None:
        return redirect_to_connections(web_origin, CallbackOutcome("failed", platform, code="oauth_callback_invalid"))
    try:
        outcome = await service.complete_oauth(principal.user_id, platform, state, code, context_from_request(request))
    except AppError as failure:
        outcome = CallbackOutcome("failed", platform, code=failure.code)
    return redirect_to_connections(web_origin, outcome)


@publishing_router.get(
    "/selections/{selection_id}",
    response_model=SelectionView,
    status_code=status.HTTP_200_OK,
    summary="List the accounts a platform returned so you can choose which to connect",
    dependencies=OAUTH_LIMIT,
    responses=problem_responses(404),
)
async def get_connection_selection(
    selection_id: str, user_id: CurrentUserIdDep, service: AccountsServiceDep
) -> SelectionView:
    return await service.read_selection(user_id, selection_id)


@publishing_router.post(
    "/selections/{selection_id}",
    response_model=SelectionResultView,
    status_code=status.HTTP_201_CREATED,
    summary="Connect the accounts you chose from a platform selection",
    dependencies=OAUTH_LIMIT,
    responses=problem_responses(404, 409),
)
async def choose_connection_accounts(
    selection_id: str,
    body: SelectionChoiceRequest,
    request: Request,
    user_id: CurrentUserIdDep,
    service: AccountsServiceDep,
) -> SelectionResultView:
    accounts = await service.finish_selection(
        user_id, selection_id, body.external_account_ids, context_from_request(request)
    )
    return SelectionResultView(accounts=accounts)
