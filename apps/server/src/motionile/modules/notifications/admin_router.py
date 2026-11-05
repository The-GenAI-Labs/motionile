from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status

from motionile.core.dependencies import CursorCodecDep, DatabaseDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.access import ModerationManageDep, SupportReadDep
from motionile.modules.audit import context_from_request
from motionile.modules.auth import enforce_csrf
from motionile.modules.notifications.suppression_schemas import (
    SuppressionCreateRequest,
    SuppressionPage,
    SuppressionQuery,
    SuppressionView,
)
from motionile.modules.notifications.suppressions import SuppressionAdminService

suppressions_admin_router = APIRouter(
    prefix="/admin/support/suppressions",
    tags=["admin-support"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
)
WRITE_LIMIT = [Depends(rate_limit("moderation.write"))]


@suppressions_admin_router.get(
    "",
    response_model=SuppressionPage,
    status_code=status.HTTP_200_OK,
    summary="List suppressed email addresses, newest first, optionally by address prefix",
    responses=problem_responses(status.HTTP_422_UNPROCESSABLE_CONTENT),
)
async def list_suppressions(
    query: Annotated[SuppressionQuery, Query()],
    request: Request,
    principal: SupportReadDep,
    database: DatabaseDep,
    cursors: CursorCodecDep,
) -> SuppressionPage:
    async with database.transaction() as session:
        service = SuppressionAdminService(session, cursors, context_from_request(request))
        return await service.page(principal.user_id, query)


@suppressions_admin_router.post(
    "",
    response_model=SuppressionView,
    status_code=status.HTTP_201_CREATED,
    summary="Suppress an email address by hand so no email is sent to it",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(status.HTTP_409_CONFLICT, status.HTTP_422_UNPROCESSABLE_CONTENT),
)
async def create_suppression(
    body: SuppressionCreateRequest,
    request: Request,
    principal: ModerationManageDep,
    database: DatabaseDep,
    cursors: CursorCodecDep,
) -> SuppressionView:
    async with database.transaction() as session:
        service = SuppressionAdminService(session, cursors, context_from_request(request))
        return await service.add(principal.user_id, body)


@suppressions_admin_router.delete(
    "/{suppression_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a suppression so email to the address is sent again",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(status.HTTP_404_NOT_FOUND),
)
async def delete_suppression(
    suppression_id: UUID,
    request: Request,
    principal: ModerationManageDep,
    database: DatabaseDep,
    cursors: CursorCodecDep,
) -> Response:
    async with database.transaction() as session:
        service = SuppressionAdminService(session, cursors, context_from_request(request))
        await service.remove(principal.user_id, suppression_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
