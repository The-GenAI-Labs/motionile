from typing import Annotated, Any, Final
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.datastructures import UploadFile

from motionile.core.dependencies import CursorCodecDep
from motionile.core.errors import problem_responses
from motionile.core.idempotency import IdempotencyGuard, idempotent, read_key
from motionile.core.ratelimit.limiter import rate_limit
from motionile.core.schemas import PageQuery
from motionile.modules.auth import enforce_csrf
from motionile.modules.media import (
    FORM_OVERHEAD_BYTES,
    FormLimits,
    file_upload_schema,
    forbidden,
    missing,
    multipart_body,
    parse_bounded_form,
    read_upload_part,
    unique_parts,
)
from motionile.modules.studio.dependencies import (
    CurrentUserIdDep,
    StudioAgentServiceDep,
    StudioAssetServiceDep,
    StudioEventsDep,
    StudioExportServiceDep,
    StudioServiceDep,
    StudioStreamSlotsDep,
)
from motionile.modules.studio.exceptions import StudioUploadTooLargeError
from motionile.modules.studio.export_service import ExportRequestContext
from motionile.modules.studio.schemas import (
    AgentTurnCreateRequest,
    AssetList,
    AssetView,
    ExportCreateRequest,
    ExportEstimateRequest,
    ExportEstimateView,
    ExportPage,
    ExportView,
    HistoryRequest,
    JobImportRequest,
    ProjectCreateRequest,
    ProjectPage,
    ProjectRenameRequest,
    ProjectView,
    RestoreRequest,
    RevisionCreateRequest,
    RevisionDetailView,
    RevisionPage,
    RevisionResultView,
)
from motionile.modules.studio.streams import stream_assets, stream_export, stream_turn

EXPORT_SCOPE: Final = "studio.export"
FILE_FIELD: Final = "file"
UPLOAD_SCHEMA_NAME: Final = "Body_studio_upload_asset"
UPLOAD_OPENAPI: Final = multipart_body(UPLOAD_SCHEMA_NAME, file_upload_schema(UPLOAD_SCHEMA_NAME))
EVENT_STREAM_HEADERS: Final = {"Cache-Control": "no-store", "X-Accel-Buffering": "no", "Connection": "keep-alive"}
WRITE: Final = [Depends(rate_limit("studio.write"))]
STANDARD_ERRORS: Final = (
    status.HTTP_401_UNAUTHORIZED,
    status.HTTP_404_NOT_FOUND,
    status.HTTP_422_UNPROCESSABLE_CONTENT,
    status.HTTP_429_TOO_MANY_REQUESTS,
)
EDIT_ERRORS: Final = (*STANDARD_ERRORS, status.HTTP_409_CONFLICT, status.HTTP_503_SERVICE_UNAVAILABLE)


def event_stream_responses(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {
        200: {"description": "Server-sent events", "content": {"text/event-stream": {"schema": {"type": "string"}}}},
        **problem_responses(*codes),
    }


studio_router = APIRouter(
    prefix="/studio",
    tags=["studio"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
)


@studio_router.get(
    "/projects",
    response_model=ProjectPage,
    status_code=status.HTTP_200_OK,
    summary="List your Studio projects, newest first",
    responses=problem_responses(*STANDARD_ERRORS),
)
async def list_projects(
    query: Annotated[PageQuery, Query()], user_id: CurrentUserIdDep, service: StudioServiceDep, cursors: CursorCodecDep
) -> ProjectPage:
    listing = await service.list_projects(user_id, cursors.decode(query.cursor) if query.cursor else None, query.limit)
    return ProjectPage(
        items=listing.items,
        next_cursor=cursors.encode(listing.next_cursor) if listing.next_cursor is not None else None,
    )


@studio_router.post(
    "/projects",
    response_model=ProjectView,
    status_code=status.HTTP_201_CREATED,
    summary="Create an empty Studio project with one video and one audio track",
    dependencies=WRITE,
    responses=problem_responses(*EDIT_ERRORS),
)
async def create_project(
    body: ProjectCreateRequest, user_id: CurrentUserIdDep, service: StudioServiceDep
) -> ProjectView:
    return await service.create_project(user_id, body)


@studio_router.get(
    "/projects/{project_id}",
    response_model=ProjectView,
    status_code=status.HTTP_200_OK,
    summary="Get a project with its timeline document and signed media URLs",
    responses=problem_responses(*STANDARD_ERRORS),
)
async def get_project(project_id: UUID, user_id: CurrentUserIdDep, service: StudioServiceDep) -> ProjectView:
    return await service.get_project(user_id, project_id)


@studio_router.patch(
    "/projects/{project_id}",
    response_model=RevisionResultView,
    status_code=status.HTTP_200_OK,
    summary="Rename a project; saved as a revision",
    dependencies=WRITE,
    responses=problem_responses(*EDIT_ERRORS),
)
async def rename_project(
    project_id: UUID, body: ProjectRenameRequest, user_id: CurrentUserIdDep, service: StudioServiceDep
) -> RevisionResultView:
    return await service.rename_project(user_id, project_id, body.name, body.base_version)


@studio_router.delete(
    "/projects/{project_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project, its media and its exports; running exports are cancelled and released",
    dependencies=WRITE,
    responses=problem_responses(*STANDARD_ERRORS),
)
async def delete_project(project_id: UUID, user_id: CurrentUserIdDep, service: StudioServiceDep) -> None:
    await service.delete_project(user_id, project_id)


@studio_router.get(
    "/projects/{project_id}/revisions",
    response_model=RevisionPage,
    status_code=status.HTTP_200_OK,
    summary="List the revisions of a project, newest first",
    responses=problem_responses(*STANDARD_ERRORS),
)
async def list_revisions(
    project_id: UUID,
    query: Annotated[PageQuery, Query()],
    user_id: CurrentUserIdDep,
    service: StudioServiceDep,
    cursors: CursorCodecDep,
) -> RevisionPage:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    listing = await service.list_revisions(user_id, project_id, cursor, query.limit)
    return RevisionPage(
        items=listing.items,
        next_cursor=cursors.encode(listing.next_cursor) if listing.next_cursor is not None else None,
    )


@studio_router.get(
    "/projects/{project_id}/revisions/{number}",
    response_model=RevisionDetailView,
    status_code=status.HTTP_200_OK,
    summary="Get one revision with the operations it applied",
    responses=problem_responses(*STANDARD_ERRORS),
)
async def get_revision(
    project_id: UUID,
    number: Annotated[int, Path(ge=1, le=2_147_483_647)],
    user_id: CurrentUserIdDep,
    service: StudioServiceDep,
) -> RevisionDetailView:
    return await service.get_revision(user_id, project_id, number)


@studio_router.post(
    "/projects/{project_id}/revisions",
    response_model=RevisionResultView,
    status_code=status.HTTP_201_CREATED,
    summary="Apply timeline operations as one revision; 409 studio_version_conflict on a stale baseVersion",
    dependencies=WRITE,
    responses=problem_responses(*EDIT_ERRORS),
)
async def create_revision(
    project_id: UUID, body: RevisionCreateRequest, user_id: CurrentUserIdDep, service: StudioServiceDep
) -> RevisionResultView:
    return await service.apply_revision(user_id, project_id, body)


@studio_router.post(
    "/projects/{project_id}/undo",
    response_model=RevisionResultView,
    status_code=status.HTTP_201_CREATED,
    summary="Undo the latest edit by applying its inverse as a new revision",
    dependencies=WRITE,
    responses=problem_responses(*EDIT_ERRORS),
)
async def undo_revision(
    project_id: UUID, body: HistoryRequest, user_id: CurrentUserIdDep, service: StudioServiceDep
) -> RevisionResultView:
    return await service.undo(user_id, project_id, body.base_version)


@studio_router.post(
    "/projects/{project_id}/redo",
    response_model=RevisionResultView,
    status_code=status.HTTP_201_CREATED,
    summary="Redo the latest undone edit as a new revision",
    dependencies=WRITE,
    responses=problem_responses(*EDIT_ERRORS),
)
async def redo_revision(
    project_id: UUID, body: HistoryRequest, user_id: CurrentUserIdDep, service: StudioServiceDep
) -> RevisionResultView:
    return await service.redo(user_id, project_id, body.base_version)


@studio_router.post(
    "/projects/{project_id}/restore",
    response_model=RevisionResultView,
    status_code=status.HTTP_201_CREATED,
    summary="Restore the timeline of an earlier revision as a new revision",
    dependencies=WRITE,
    responses=problem_responses(*EDIT_ERRORS),
)
async def restore_revision(
    project_id: UUID, body: RestoreRequest, user_id: CurrentUserIdDep, service: StudioServiceDep
) -> RevisionResultView:
    return await service.restore(user_id, project_id, body.number, body.base_version)


@studio_router.get(
    "/projects/{project_id}/assets",
    response_model=AssetList,
    status_code=status.HTTP_200_OK,
    summary="List the media of a project with signed proxy, poster, thumbnail and waveform URLs",
    responses=problem_responses(*STANDARD_ERRORS),
)
async def list_assets(project_id: UUID, user_id: CurrentUserIdDep, service: StudioAssetServiceDep) -> AssetList:
    return AssetList(items=await service.list_assets(user_id, project_id))


@studio_router.get(
    "/projects/{project_id}/assets/events",
    response_model=None,
    response_class=StreamingResponse,
    status_code=status.HTTP_200_OK,
    summary="Stream media processing changes of a project as server-sent events",
    responses=event_stream_responses(*STANDARD_ERRORS),
)
async def follow_assets(  # noqa: PLR0913, PLR0917
    project_id: UUID,
    request: Request,
    user_id: CurrentUserIdDep,
    service: StudioAssetServiceDep,
    events: StudioEventsDep,
    slots: StudioStreamSlotsDep,
) -> StreamingResponse:
    await service.list_assets(user_id, project_id)
    lease = await slots.acquire(user_id)

    async def snapshot() -> list[AssetView]:
        return await service.list_assets(user_id, project_id)

    stream = stream_assets(events, project_id, snapshot, lease, is_disconnected=request.is_disconnected)
    return StreamingResponse(stream, media_type="text/event-stream", headers=EVENT_STREAM_HEADERS)


@studio_router.get(
    "/projects/{project_id}/assets/{asset_id}",
    response_model=AssetView,
    status_code=status.HTTP_200_OK,
    summary="Get one media item of a project",
    responses=problem_responses(*STANDARD_ERRORS),
)
async def get_asset(
    project_id: UUID, asset_id: UUID, user_id: CurrentUserIdDep, service: StudioAssetServiceDep
) -> AssetView:
    return await service.get_asset(user_id, project_id, asset_id)


@studio_router.post(
    "/projects/{project_id}/assets/imports",
    response_model=AssetView,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Import a completed Motionile video of yours; the edit proxy is prepared in the background",
    dependencies=[Depends(rate_limit("studio.upload"))],
    responses=problem_responses(*EDIT_ERRORS),
)
async def import_job(
    project_id: UUID, body: JobImportRequest, user_id: CurrentUserIdDep, service: StudioAssetServiceDep
) -> AssetView:
    return await service.import_job(user_id, project_id, body)


async def read_upload(request: Request, max_bytes: int) -> tuple[bytes, str | None]:
    limits = FormLimits(max_bytes + FORM_OVERHEAD_BYTES, max_files=1, max_fields=1, max_field_bytes=max_bytes)
    form = await parse_bounded_form(request, limits, StudioUploadTooLargeError, required_field=FILE_FIELD)
    try:
        part = unique_parts(form, frozenset({FILE_FIELD})).get(FILE_FIELD)
        if part is None:
            raise missing(FILE_FIELD)
        if not isinstance(part, UploadFile):
            raise forbidden([FILE_FIELD])
        data = await read_upload_part(part, max_bytes, StudioUploadTooLargeError)
        filename = part.filename
    finally:
        await form.close()
    return data, filename


@studio_router.put(
    "/projects/{project_id}/assets/uploads",
    response_model=AssetView,
    status_code=status.HTTP_201_CREATED,
    summary="Upload footage (MP4, MOV, WebM, MP3 or WAV); it is scanned, probed and prepared in the background",
    dependencies=[Depends(rate_limit("studio.upload"))],
    responses=problem_responses(*EDIT_ERRORS, status.HTTP_413_CONTENT_TOO_LARGE),
    openapi_extra=UPLOAD_OPENAPI,
)
async def upload_asset(
    project_id: UUID, request: Request, user_id: CurrentUserIdDep, service: StudioAssetServiceDep
) -> AssetView:
    data, filename = await read_upload(request, await service.upload_limit())
    return await service.upload(user_id, project_id, data, filename)


@studio_router.delete(
    "/projects/{project_id}/assets/{asset_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a media item that no clip uses",
    dependencies=WRITE,
    responses=problem_responses(*EDIT_ERRORS),
)
async def delete_asset(
    project_id: UUID, asset_id: UUID, user_id: CurrentUserIdDep, service: StudioAssetServiceDep
) -> None:
    await service.delete_asset(user_id, project_id, asset_id)


@studio_router.post(
    "/projects/{project_id}/agent",
    response_model=None,
    response_class=StreamingResponse,
    status_code=status.HTTP_200_OK,
    summary="Ask the Studio agent for an edit; streams turn.started, turn.completed or turn.failed events",
    dependencies=[Depends(rate_limit("studio.agent"))],
    responses=event_stream_responses(*EDIT_ERRORS),
)
async def run_agent_turn(
    project_id: UUID,
    body: AgentTurnCreateRequest,
    user_id: CurrentUserIdDep,
    service: StudioAgentServiceDep,
    slots: StudioStreamSlotsDep,
) -> StreamingResponse:
    await service.prepare(user_id, project_id)
    lease = await slots.acquire(user_id)
    stream = stream_turn(lambda emit: service.run_turn(user_id, project_id, body, emit), lease)
    return StreamingResponse(stream, media_type="text/event-stream", headers=EVENT_STREAM_HEADERS)


@studio_router.post(
    "/projects/{project_id}/exports/estimate",
    response_model=ExportEstimateView,
    status_code=status.HTTP_200_OK,
    summary="Price an export of the current timeline without reserving anything",
    responses=problem_responses(*STANDARD_ERRORS),
)
async def estimate_export(
    project_id: UUID, body: ExportEstimateRequest, user_id: CurrentUserIdDep, service: StudioExportServiceDep
) -> ExportEstimateView:
    return await service.estimate(user_id, project_id, body.resolution)


@studio_router.post(
    "/projects/{project_id}/exports",
    response_model=ExportView,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Export the timeline to a signed MP4; needs an Idempotency-Key and reserves the estimate",
    dependencies=[Depends(rate_limit("studio.export"))],
    responses=problem_responses(*EDIT_ERRORS, status.HTTP_400_BAD_REQUEST, status.HTTP_402_PAYMENT_REQUIRED),
)
async def create_export(  # noqa: PLR0913, PLR0917
    project_id: UUID,
    body: ExportCreateRequest,
    request: Request,
    user_id: CurrentUserIdDep,
    service: StudioExportServiceDep,
    guard: Annotated[IdempotencyGuard, Depends(idempotent(EXPORT_SCOPE))],
) -> JSONResponse:
    view = await service.create(user_id, project_id, body, ExportRequestContext(idempotency_key=read_key(request)))
    return await guard.respond(
        view, status_code=status.HTTP_202_ACCEPTED, headers={"Location": f"/v1/studio/exports/{view.id}"}
    )


@studio_router.get(
    "/projects/{project_id}/exports",
    response_model=ExportPage,
    status_code=status.HTTP_200_OK,
    summary="List the exports of a project, newest first",
    responses=problem_responses(*STANDARD_ERRORS),
)
async def list_exports(
    project_id: UUID,
    query: Annotated[PageQuery, Query()],
    user_id: CurrentUserIdDep,
    service: StudioExportServiceDep,
    cursors: CursorCodecDep,
) -> ExportPage:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    listing = await service.list_exports(user_id, project_id, cursor, query.limit)
    return ExportPage(
        items=listing.items,
        next_cursor=cursors.encode(listing.next_cursor) if listing.next_cursor is not None else None,
    )


@studio_router.get(
    "/exports/{export_id}",
    response_model=ExportView,
    status_code=status.HTTP_200_OK,
    summary="Get one export with the signed video URL once completed",
    responses=problem_responses(*STANDARD_ERRORS),
)
async def get_export(export_id: UUID, user_id: CurrentUserIdDep, service: StudioExportServiceDep) -> ExportView:
    return await service.get(user_id, export_id)


@studio_router.post(
    "/exports/{export_id}/cancel",
    response_model=ExportView,
    status_code=status.HTTP_200_OK,
    summary="Cancel a queued or running export; its credits are released",
    dependencies=WRITE,
    responses=problem_responses(*EDIT_ERRORS),
)
async def cancel_export(export_id: UUID, user_id: CurrentUserIdDep, service: StudioExportServiceDep) -> ExportView:
    return await service.cancel(user_id, export_id)


@studio_router.get(
    "/exports/{export_id}/events",
    response_model=None,
    response_class=StreamingResponse,
    status_code=status.HTTP_200_OK,
    summary="Stream the progress of an export as server-sent events",
    responses=event_stream_responses(*STANDARD_ERRORS),
)
async def follow_export(  # noqa: PLR0913, PLR0917
    export_id: UUID,
    request: Request,
    user_id: CurrentUserIdDep,
    service: StudioExportServiceDep,
    events: StudioEventsDep,
    slots: StudioStreamSlotsDep,
) -> StreamingResponse:
    await service.get(user_id, export_id)
    lease = await slots.acquire(user_id)

    async def snapshot() -> ExportView:
        return await service.get(user_id, export_id)

    stream = stream_export(events, export_id, snapshot, lease, is_disconnected=request.is_disconnected)
    return StreamingResponse(stream, media_type="text/event-stream", headers=EVENT_STREAM_HEADERS)
