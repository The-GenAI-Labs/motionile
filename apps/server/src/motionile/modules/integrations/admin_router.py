from typing import Annotated, Final
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status

from motionile.core.dependencies import CursorCodecDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.audit import context_from_request
from motionile.modules.auth import enforce_csrf
from motionile.modules.integrations.dependencies import (
    IntegrationsAdminIdDep,
    IntegrationsAdminServiceDep,
    IntegrationsAdminSessionDep,
)
from motionile.modules.integrations.schemas import (
    AdminClientPage,
    AdminClientQuery,
    AdminClientView,
    ClientBlockRequest,
    ClientScopesRequest,
    ClientScopesView,
    ManualClientCreatedView,
    ManualClientCreateRequest,
)

NO_STORE: Final = {"Cache-Control": "no-store", "Pragma": "no-cache"}
WRITE_LIMIT: Final = [Depends(rate_limit("integrations.write"))]

integrations_admin_router = APIRouter(
    prefix="/admin/integrations",
    tags=["admin-integrations"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 403, 404, 422),
)


@integrations_admin_router.get(
    "/clients",
    response_model=AdminClientPage,
    status_code=status.HTTP_200_OK,
    summary="Search MCP clients with their registration type, verification, block state and grant count",
)
async def list_clients(
    query: Annotated[AdminClientQuery, Query()],
    _: IntegrationsAdminIdDep,
    service: IntegrationsAdminServiceDep,
    cursors: CursorCodecDep,
) -> AdminClientPage:
    page = await service.clients(query, cursors.decode(query.cursor) if query.cursor else None)
    return AdminClientPage(
        items=page.items, next_cursor=cursors.encode(page.next_cursor) if page.next_cursor is not None else None
    )


@integrations_admin_router.post(
    "/clients",
    response_model=ManualClientCreatedView,
    status_code=status.HTTP_201_CREATED,
    summary="Create a manually registered MCP client; a confidential client's secret is returned once",
    dependencies=WRITE_LIMIT,
)
async def create_client(
    body: ManualClientCreateRequest,
    request: Request,
    response: Response,
    admin_id: IntegrationsAdminIdDep,
    service: IntegrationsAdminServiceDep,
) -> ManualClientCreatedView:
    created = await service.create_manual(admin_id, body, context_from_request(request))
    response.headers.update(NO_STORE)
    return created


@integrations_admin_router.get(
    "/clients/{client_pk}",
    response_model=AdminClientView,
    status_code=status.HTTP_200_OK,
    summary="Read one MCP client with its authentication method, scope ceiling and grant count",
)
async def read_client(
    client_pk: UUID, _: IntegrationsAdminIdDep, service: IntegrationsAdminServiceDep
) -> AdminClientView:
    return await service.client(client_pk)


@integrations_admin_router.put(
    "/clients/{client_pk}/scopes",
    response_model=ClientScopesView,
    status_code=status.HTTP_200_OK,
    summary="Set the scope ceiling of an MCP client; live grants above it are narrowed or revoked",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409),
)
async def set_client_scopes(
    client_pk: UUID,
    body: ClientScopesRequest,
    request: Request,
    admin: IntegrationsAdminSessionDep,
    service: IntegrationsAdminServiceDep,
) -> ClientScopesView:
    return await service.set_allowed_scopes(
        admin.user_id, client_pk, body, context_from_request(request), family_id=admin.family_id
    )


@integrations_admin_router.post(
    "/clients/{client_pk}/block",
    response_model=AdminClientView,
    status_code=status.HTTP_200_OK,
    summary="Block an MCP client and revoke every grant it holds",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409),
)
async def block_client(
    client_pk: UUID,
    body: ClientBlockRequest,
    request: Request,
    admin_id: IntegrationsAdminIdDep,
    service: IntegrationsAdminServiceDep,
) -> AdminClientView:
    return await service.block(admin_id, client_pk, body, context_from_request(request))


@integrations_admin_router.post(
    "/clients/{client_pk}/unblock",
    response_model=AdminClientView,
    status_code=status.HTTP_200_OK,
    summary="Unblock an MCP client; revoked grants stay revoked",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409),
)
async def unblock_client(
    client_pk: UUID, request: Request, admin_id: IntegrationsAdminIdDep, service: IntegrationsAdminServiceDep
) -> AdminClientView:
    return await service.unblock(admin_id, client_pk, context_from_request(request))


@integrations_admin_router.post(
    "/clients/{client_pk}/verify",
    response_model=AdminClientView,
    status_code=status.HTTP_200_OK,
    summary="Mark an MCP client as verified so the consent page shows no warning",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409),
)
async def verify_client(
    client_pk: UUID, request: Request, admin_id: IntegrationsAdminIdDep, service: IntegrationsAdminServiceDep
) -> AdminClientView:
    return await service.set_verified(admin_id, client_pk, context_from_request(request), verified=True)


@integrations_admin_router.post(
    "/clients/{client_pk}/unverify",
    response_model=AdminClientView,
    status_code=status.HTTP_200_OK,
    summary="Remove the verified mark from an MCP client",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409),
)
async def unverify_client(
    client_pk: UUID, request: Request, admin_id: IntegrationsAdminIdDep, service: IntegrationsAdminServiceDep
) -> AdminClientView:
    return await service.set_verified(admin_id, client_pk, context_from_request(request), verified=False)
