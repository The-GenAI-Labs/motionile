from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

from motionile.core.dependencies import CursorCodecDep
from motionile.core.errors import problem_responses
from motionile.core.idempotency import IdempotencyGuard, idempotent
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.audit import context_from_request
from motionile.modules.auth import enforce_csrf
from motionile.modules.media import StreamSlotsDep
from motionile.modules.publishing.dependencies import CurrentUserIdDep
from motionile.modules.publishing.publication_dependencies import (
    PublicationEventsDep,
    PublicationsServiceDep,
    PublishFlowDep,
)
from motionile.modules.publishing.publication_schemas import (
    PublicationCreateRequest,
    PublicationEstimateView,
    PublicationListQuery,
    PublicationPage,
    PublicationUpdateRequest,
    PublicationView,
    TargetResolveRequest,
    ValidationView,
)
from motionile.modules.publishing.publication_service import PublicationsService
from motionile.modules.publishing.stream import stream_publication_events

PUBLISH_SCOPE = "publications.publish"
RETRY_SCOPE = "publications.retry"
RESOLVE_SCOPE = "publications.resolve"

publications_router = APIRouter(
    prefix="/publications",
    tags=["publications"],
    dependencies=[Depends(enforce_csrf)],
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED),
)
DEFAULT_LIMIT = [Depends(rate_limit("api.default"))]
WRITE_LIMIT = [Depends(rate_limit("publishing.write"))]
PUBLISH_LIMIT = [Depends(rate_limit("publishing.publish"))]
EVENT_STREAM_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no", "Connection": "keep-alive"}
EVENT_STREAM_RESPONSES: dict[int | str, dict[str, object]] = {
    200: {"description": "Server-sent events", "content": {"text/event-stream": {"schema": {"type": "string"}}}},
    **problem_responses(401, 404, 429),
}


@publications_router.post(
    "",
    response_model=PublicationView,
    status_code=status.HTTP_201_CREATED,
    summary="Create a draft publication from a finished video and the accounts to post to",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404, 409, 422),
)
async def create_publication(
    body: PublicationCreateRequest, request: Request, user_id: CurrentUserIdDep, service: PublicationsServiceDep
) -> PublicationView:
    return await service.create(user_id, body, context_from_request(request))


@publications_router.get(
    "",
    response_model=PublicationPage,
    status_code=status.HTTP_200_OK,
    summary="List your publications, newest first",
    dependencies=DEFAULT_LIMIT,
    responses=problem_responses(422),
)
async def list_publications(
    query: Annotated[PublicationListQuery, Query()],
    user_id: CurrentUserIdDep,
    service: PublicationsServiceDep,
    cursors: CursorCodecDep,
) -> PublicationPage:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    page = await service.list_publications(user_id, cursor, query.limit, status=query.status, job_id=query.job_id)
    return PublicationPage(
        items=page.items,
        next_cursor=cursors.encode(page.next_cursor) if page.next_cursor is not None else None,
    )


@publications_router.get(
    "/{publication_id}",
    response_model=PublicationView,
    status_code=status.HTTP_200_OK,
    summary="Get one of your publications with every target",
    dependencies=DEFAULT_LIMIT,
    responses=problem_responses(404),
)
async def get_publication(
    publication_id: UUID, user_id: CurrentUserIdDep, service: PublicationsServiceDep
) -> PublicationView:
    return await service.get(user_id, publication_id)


@publications_router.patch(
    "/{publication_id}",
    response_model=PublicationView,
    status_code=status.HTTP_200_OK,
    summary="Edit a draft publication: captions, settings, schedule and targets",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404, 409, 422),
)
async def update_publication(
    publication_id: UUID,
    body: PublicationUpdateRequest,
    request: Request,
    user_id: CurrentUserIdDep,
    service: PublicationsServiceDep,
) -> PublicationView:
    return await service.update(user_id, publication_id, body, context_from_request(request))


@publications_router.post(
    "/{publication_id}/validate",
    response_model=ValidationView,
    status_code=status.HTTP_200_OK,
    summary="Check every target against the platform limits and the live limits of its account",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404),
)
async def validate_publication(
    publication_id: UUID, user_id: CurrentUserIdDep, service: PublicationsServiceDep
) -> ValidationView:
    return await service.validate(user_id, publication_id)


@publications_router.get(
    "/{publication_id}/estimate",
    response_model=PublicationEstimateView,
    status_code=status.HTTP_200_OK,
    summary="Estimate the credits publishing would cost per target",
    dependencies=DEFAULT_LIMIT,
    responses=problem_responses(404),
)
async def estimate_publication(
    publication_id: UUID, user_id: CurrentUserIdDep, service: PublicationsServiceDep
) -> PublicationEstimateView:
    return await service.estimate(user_id, publication_id)


@publications_router.post(
    "/{publication_id}/publish",
    response_model=PublicationView,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Publish now or at the scheduled time; reserves the credits of every target",
    dependencies=PUBLISH_LIMIT,
    responses=problem_responses(402, 404, 409, 422),
)
async def publish_publication(
    publication_id: UUID,
    request: Request,
    user_id: CurrentUserIdDep,
    flow: PublishFlowDep,
    guard: Annotated[IdempotencyGuard, Depends(idempotent(PUBLISH_SCOPE))],
) -> JSONResponse:
    view = await flow.publish(user_id, publication_id, context_from_request(request))
    return await guard.respond(view, status_code=status.HTTP_202_ACCEPTED)


@publications_router.post(
    "/{publication_id}/cancel",
    response_model=PublicationView,
    status_code=status.HTTP_200_OK,
    summary="Cancel a draft or scheduled publication and release its reserved credits",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404, 409),
)
async def cancel_publication(
    publication_id: UUID, request: Request, user_id: CurrentUserIdDep, flow: PublishFlowDep
) -> PublicationView:
    return await flow.cancel(user_id, publication_id, context_from_request(request))


@publications_router.post(
    "/{publication_id}/targets/{target_id}/retry",
    response_model=PublicationView,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Retry a failed target with a new credit reservation",
    dependencies=PUBLISH_LIMIT,
    responses=problem_responses(402, 404, 409, 422),
)
async def retry_publication_target(  # noqa: PLR0913, PLR0917
    publication_id: UUID,
    target_id: UUID,
    request: Request,
    user_id: CurrentUserIdDep,
    flow: PublishFlowDep,
    guard: Annotated[IdempotencyGuard, Depends(idempotent(RETRY_SCOPE))],
) -> JSONResponse:
    view = await flow.retry_target(user_id, publication_id, target_id, context_from_request(request))
    return await guard.respond(view, status_code=status.HTTP_202_ACCEPTED)


@publications_router.post(
    "/{publication_id}/targets/{target_id}/resolve",
    response_model=PublicationView,
    status_code=status.HTTP_200_OK,
    summary="Settle a target with an unknown outcome: mark it published with its link, or retry it",
    dependencies=PUBLISH_LIMIT,
    responses=problem_responses(402, 404, 409, 422),
)
async def resolve_publication_target(  # noqa: PLR0913, PLR0917
    publication_id: UUID,
    target_id: UUID,
    body: TargetResolveRequest,
    request: Request,
    user_id: CurrentUserIdDep,
    flow: PublishFlowDep,
    guard: Annotated[IdempotencyGuard, Depends(idempotent(RESOLVE_SCOPE))],
) -> JSONResponse:
    view = await flow.resolve_target(user_id, publication_id, target_id, body, context_from_request(request))
    return await guard.respond(view, status_code=status.HTTP_200_OK)


@publications_router.get(
    "/{publication_id}/events",
    response_model=None,
    response_class=StreamingResponse,
    status_code=status.HTTP_200_OK,
    summary="Stream the progress of one of your publications as server-sent events",
    dependencies=DEFAULT_LIMIT,
    responses=EVENT_STREAM_RESPONSES,
)
async def follow_publication_events(  # noqa: PLR0913, PLR0917
    publication_id: UUID,
    request: Request,
    user_id: CurrentUserIdDep,
    service: PublicationsServiceDep,
    events: PublicationEventsDep,
    slots: StreamSlotsDep,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID", max_length=64)] = None,
) -> StreamingResponse:
    del last_event_id
    await service.get(user_id, publication_id)
    lease = await slots.acquire(user_id)
    stream = stream_publication_events(
        PublicationSource(service, user_id, publication_id),
        events,
        publication_id,
        is_disconnected=request.is_disconnected,
        lease=lease,
    )
    return StreamingResponse(
        stream, media_type="text/event-stream", headers=EVENT_STREAM_HEADERS, background=BackgroundTask(lease.release)
    )


class PublicationSource:
    def __init__(self, service: PublicationsService, user_id: UUID, publication_id: UUID) -> None:
        self._service = service
        self._user_id = user_id
        self._publication_id = publication_id

    async def snapshot(self) -> PublicationView:
        return await self._service.get(self._user_id, self._publication_id)
