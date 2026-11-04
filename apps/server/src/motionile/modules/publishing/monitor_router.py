from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status

from motionile.core.dependencies import CursorCodecDep
from motionile.core.errors import UnauthorizedError, problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.access import PublishingReadAllDep
from motionile.modules.audit import AuditContext, context_from_request
from motionile.modules.auth import enforce_csrf
from motionile.modules.publishing.admin_repository import MonitorFilter
from motionile.modules.publishing.admin_schemas import (
    AdminPublicationPage,
    AdminPublicationQuery,
    AdminPublicationView,
    AdminTargetView,
    StatisticsQuery,
    StatisticsView,
)
from motionile.modules.publishing.publication_dependencies import AdminPublishingDep

publishing_monitor_router = APIRouter(
    prefix="/admin/publishing",
    tags=["admin-publishing"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 403, 404, 422),
)


@dataclass(frozen=True, slots=True)
class MonitorCall:
    actor_id: UUID
    context: AuditContext


def monitor_call(request: Request, principal: PublishingReadAllDep) -> MonitorCall:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return MonitorCall(principal.user_id, context_from_request(request))


MonitorCallDep = Annotated[MonitorCall, Depends(monitor_call)]


@publishing_monitor_router.get(
    "/publications",
    response_model=AdminPublicationPage,
    status_code=status.HTTP_200_OK,
    summary="Monitor the publications of every user; filter the failed and the unknown ones",
)
async def list_monitored_publications(
    query: Annotated[AdminPublicationQuery, Query()],
    _: PublishingReadAllDep,
    service: AdminPublishingDep,
    cursors: CursorCodecDep,
) -> AdminPublicationPage:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    selection = MonitorFilter(
        status=query.status,
        platform=query.platform.value if query.platform is not None else None,
        problem=query.problem,
        user_id=query.user_id,
    )
    page = await service.list_publications(selection, cursor, query.limit)
    return AdminPublicationPage(
        items=page.items,
        next_cursor=cursors.encode(page.next_cursor) if page.next_cursor is not None else None,
    )


@publishing_monitor_router.get(
    "/publications/{publication_id}",
    response_model=AdminPublicationView,
    status_code=status.HTTP_200_OK,
    summary="Inspect one publication with the attempts, classified errors and checkpoints of every target",
)
async def get_monitored_publication(
    publication_id: UUID, _: PublishingReadAllDep, service: AdminPublishingDep
) -> AdminPublicationView:
    return await service.get(publication_id)


@publishing_monitor_router.post(
    "/targets/{target_id}/reprocess",
    response_model=AdminTargetView,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run a stuck target again or re-check an unknown one",
    dependencies=[Depends(rate_limit("publishing.write"))],
    responses=problem_responses(409),
)
async def reprocess_publication_target(
    target_id: UUID, call: MonitorCallDep, service: AdminPublishingDep
) -> AdminTargetView:
    return await service.reprocess(target_id, call.actor_id, call.context)


@publishing_monitor_router.get(
    "/statistics",
    response_model=StatisticsView,
    status_code=status.HTTP_200_OK,
    summary="Success rate, average time to publish and credits charged per platform",
)
async def publishing_statistics(
    query: Annotated[StatisticsQuery, Query()], _: PublishingReadAllDep, service: AdminPublishingDep
) -> StatisticsView:
    return await service.statistics(query.days)
