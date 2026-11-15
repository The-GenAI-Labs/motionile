from typing import Annotated, Final
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status

from motionile.core.dependencies import CursorCodecDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.audit import context_from_request
from motionile.modules.auth import enforce_csrf
from motionile.modules.integrations.dependencies import (
    IntegrationsServiceDep,
    IntegrationsSessionDep,
    IntegrationsUserIdDep,
)
from motionile.modules.integrations.schemas import (
    ApiKeyCreatedView,
    ApiKeyCreateRequest,
    ApiKeyPage,
    GrantPage,
    GrantUpdateRequest,
    GrantView,
    IntegrationsPageQuery,
)

NO_STORE: Final = {"Cache-Control": "no-store", "Pragma": "no-cache"}
WRITE_LIMIT: Final = [Depends(rate_limit("integrations.write"))]

integrations_router = APIRouter(
    prefix="/integrations",
    tags=["integrations"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 403, 422),
)


@integrations_router.get(
    "/grants",
    response_model=GrantPage,
    status_code=status.HTTP_200_OK,
    summary="List the MCP clients you connected to your account",
)
async def list_grants(
    query: Annotated[IntegrationsPageQuery, Query()],
    user_id: IntegrationsUserIdDep,
    service: IntegrationsServiceDep,
    cursors: CursorCodecDep,
) -> GrantPage:
    page = await service.grants(user_id, cursors.decode(query.cursor) if query.cursor else None, query.limit)
    return GrantPage(
        items=page.items, next_cursor=cursors.encode(page.next_cursor) if page.next_cursor is not None else None
    )


@integrations_router.patch(
    "/grants/{grant_id}",
    response_model=GrantView,
    status_code=status.HTTP_200_OK,
    summary="Change the daily credit limit of a connected MCP client",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404),
)
async def update_grant(
    grant_id: UUID,
    body: GrantUpdateRequest,
    request: Request,
    user_id: IntegrationsUserIdDep,
    service: IntegrationsServiceDep,
) -> GrantView:
    return await service.update_grant(user_id, grant_id, body, context_from_request(request))


@integrations_router.delete(
    "/grants/{grant_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Disconnect an MCP client and revoke its tokens",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404),
)
async def revoke_grant(
    grant_id: UUID, request: Request, user_id: IntegrationsUserIdDep, service: IntegrationsServiceDep
) -> None:
    await service.revoke_grant(user_id, grant_id, context_from_request(request))


@integrations_router.get(
    "/api-keys",
    response_model=ApiKeyPage,
    status_code=status.HTTP_200_OK,
    summary="List your MCP API keys",
)
async def list_api_keys(
    query: Annotated[IntegrationsPageQuery, Query()],
    user_id: IntegrationsUserIdDep,
    service: IntegrationsServiceDep,
    cursors: CursorCodecDep,
) -> ApiKeyPage:
    page = await service.api_keys(user_id, cursors.decode(query.cursor) if query.cursor else None, query.limit)
    return ApiKeyPage(
        items=page.items, next_cursor=cursors.encode(page.next_cursor) if page.next_cursor is not None else None
    )


@integrations_router.post(
    "/api-keys",
    response_model=ApiKeyCreatedView,
    status_code=status.HTTP_201_CREATED,
    summary="Create an MCP API key; the full key is returned only once",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(403, 409),
)
async def create_api_key(
    body: ApiKeyCreateRequest,
    request: Request,
    response: Response,
    owner: IntegrationsSessionDep,
    service: IntegrationsServiceDep,
) -> ApiKeyCreatedView:
    created = await service.create_api_key(
        owner.user_id, body, context_from_request(request), family_id=owner.family_id
    )
    response.headers.update(NO_STORE)
    return created


@integrations_router.delete(
    "/api-keys/{key_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke an MCP API key",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404),
)
async def revoke_api_key(
    key_id: UUID, request: Request, user_id: IntegrationsUserIdDep, service: IntegrationsServiceDep
) -> None:
    await service.revoke_api_key(user_id, key_id, context_from_request(request))
