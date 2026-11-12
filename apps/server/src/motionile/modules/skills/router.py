from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from starlette.datastructures import UploadFile

from motionile.core.dependencies import CursorCodecDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.audit import context_from_request
from motionile.modules.auth import enforce_csrf
from motionile.modules.media import (
    FORM_OVERHEAD_BYTES,
    FormLimits,
    file_upload_schema,
    missing,
    multipart_body,
    parse_bounded_form,
    read_upload_part,
    unique_parts,
)
from motionile.modules.skills.dependencies import CurrentUserIdDep, UserSkillsServiceDep
from motionile.modules.skills.exceptions import SkillUploadTooLargeError
from motionile.modules.skills.user_domain import MAX_TOTAL_BYTES
from motionile.modules.skills.user_schemas import (
    ExportQuery,
    ImportResultView,
    RollbackRequest,
    SkillDraft,
    SkillListQuery,
    SkillListView,
    UserSkillDetailView,
    UserSkillVersionDetailView,
    UserSkillVersionPage,
    ValidationReportView,
)
from motionile.modules.skills.user_views import skill_view

FILE_FIELD = "file"
UPLOAD_FIELDS = frozenset({FILE_FIELD})
IMPORT_BODY = "Body_skills_import_skill"
VALIDATE_BODY = "Body_skills_validate_skill_archive"
IMPORT_OPENAPI = multipart_body(IMPORT_BODY, file_upload_schema(IMPORT_BODY))
VALIDATE_OPENAPI = multipart_body(VALIDATE_BODY, file_upload_schema(VALIDATE_BODY))
ZIP_MEDIA_TYPE = "application/zip"
ZIP_RESPONSE: dict[int | str, dict[str, object]] = {
    status.HTTP_200_OK: {
        "description": "The skill as a .zip archive in Claude's layout",
        "content": {ZIP_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}},
    }
}

skills_router = APIRouter(
    prefix="/skills",
    tags=["skills"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 404, 422),
)
WRITE_LIMIT = [Depends(rate_limit("skills.write"))]
VALIDATE_LIMIT = [Depends(rate_limit("skills.validate"))]


async def archive_upload(request: Request) -> bytes:
    limits = FormLimits(MAX_TOTAL_BYTES + FORM_OVERHEAD_BYTES, max_files=2, max_fields=len(UPLOAD_FIELDS) + 2)
    form = await parse_bounded_form(request, limits, SkillUploadTooLargeError, required_field=FILE_FIELD)
    try:
        file = unique_parts(form, UPLOAD_FIELDS).get(FILE_FIELD)
        if not isinstance(file, UploadFile):
            raise missing(FILE_FIELD)
        return await read_upload_part(file, MAX_TOTAL_BYTES, SkillUploadTooLargeError)
    finally:
        await form.close()


ArchiveUploadDep = Annotated[bytes, Depends(archive_upload)]


@skills_router.get(
    "",
    response_model=SkillListView,
    status_code=status.HTTP_200_OK,
    summary="List your skills and the summaries of the built-in skills, never any skill text of the built-in ones",
)
async def list_skills(
    query: Annotated[SkillListQuery, Query()],
    user_id: CurrentUserIdDep,
    service: UserSkillsServiceDep,
    cursors: CursorCodecDep,
) -> SkillListView:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    listing = await service.list_skills(user_id, query.layer, cursor, query.limit)
    return SkillListView(
        items=[skill_view(item) for item in listing.items],
        next_cursor=cursors.encode(listing.next_cursor) if listing.next_cursor is not None else None,
        system=listing.system,
    )


@skills_router.post(
    "",
    response_model=UserSkillDetailView,
    status_code=status.HTTP_201_CREATED,
    summary="Create a skill; its first version is scanned in the background before it can be used",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409, 503),
)
async def create_skill(
    body: SkillDraft, request: Request, user_id: CurrentUserIdDep, service: UserSkillsServiceDep
) -> UserSkillDetailView:
    return await service.create(user_id, body, context_from_request(request))


@skills_router.post(
    "/import",
    response_model=ImportResultView,
    status_code=status.HTTP_201_CREATED,
    summary="Import a skill from a .zip archive in Claude's layout",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409, 413, 503),
    openapi_extra=IMPORT_OPENAPI,
)
async def import_skill(
    content: ArchiveUploadDep, request: Request, user_id: CurrentUserIdDep, service: UserSkillsServiceDep
) -> ImportResultView:
    return await service.import_archive(user_id, content, context_from_request(request))


@skills_router.post(
    "/validate",
    response_model=ValidationReportView,
    status_code=status.HTTP_200_OK,
    summary="Validate a .zip archive and report its errors and warnings without saving anything",
    dependencies=VALIDATE_LIMIT,
    responses=problem_responses(413, 503),
    openapi_extra=VALIDATE_OPENAPI,
)
async def validate_skill_archive(
    content: ArchiveUploadDep, user_id: CurrentUserIdDep, service: UserSkillsServiceDep
) -> ValidationReportView:
    return await service.validate_archive(user_id, content)


@skills_router.post(
    "/validate/draft",
    response_model=ValidationReportView,
    status_code=status.HTTP_200_OK,
    summary="Validate a skill draft and report its errors and warnings without saving anything",
    dependencies=VALIDATE_LIMIT,
    responses=problem_responses(503),
)
async def validate_skill_draft(
    body: SkillDraft, _: CurrentUserIdDep, service: UserSkillsServiceDep
) -> ValidationReportView:
    return await service.validate_draft(body)


@skills_router.get(
    "/{skill_id}",
    response_model=UserSkillDetailView,
    status_code=status.HTTP_200_OK,
    summary="Get one of your skills with its versions",
)
async def get_skill(skill_id: UUID, user_id: CurrentUserIdDep, service: UserSkillsServiceDep) -> UserSkillDetailView:
    return await service.get(user_id, skill_id)


@skills_router.put(
    "/{skill_id}",
    response_model=UserSkillDetailView,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Save a new version of a skill; the previous passed version stays in use until the new one passes",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409, 503),
)
async def update_skill(
    skill_id: UUID, body: SkillDraft, request: Request, user_id: CurrentUserIdDep, service: UserSkillsServiceDep
) -> UserSkillDetailView:
    return await service.update(user_id, skill_id, body, context_from_request(request))


@skills_router.get(
    "/{skill_id}/versions",
    response_model=UserSkillVersionPage,
    status_code=status.HTTP_200_OK,
    summary="List the versions of a skill with their scan status and reasons",
)
async def list_skill_versions(
    skill_id: UUID, user_id: CurrentUserIdDep, service: UserSkillsServiceDep
) -> UserSkillVersionPage:
    return UserSkillVersionPage(items=await service.versions(user_id, skill_id))


@skills_router.get(
    "/{skill_id}/versions/{number}",
    response_model=UserSkillVersionDetailView,
    status_code=status.HTTP_200_OK,
    summary="Get one version of a skill with its text, files, scan status and reasons",
)
async def get_skill_version(
    skill_id: UUID, number: int, user_id: CurrentUserIdDep, service: UserSkillsServiceDep
) -> UserSkillVersionDetailView:
    return await service.version(user_id, skill_id, number)


@skills_router.post(
    "/{skill_id}/rollback",
    response_model=UserSkillDetailView,
    status_code=status.HTTP_200_OK,
    summary="Make an earlier version that passed the scan the current version again",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409),
)
async def rollback_skill(
    skill_id: UUID, body: RollbackRequest, request: Request, user_id: CurrentUserIdDep, service: UserSkillsServiceDep
) -> UserSkillDetailView:
    return await service.rollback(user_id, skill_id, body.version, context_from_request(request))


@skills_router.post(
    "/{skill_id}/enable",
    response_model=UserSkillDetailView,
    status_code=status.HTTP_200_OK,
    summary="Enable a skill so that it can be routed and pinned",
    dependencies=WRITE_LIMIT,
)
async def enable_skill(
    skill_id: UUID, request: Request, user_id: CurrentUserIdDep, service: UserSkillsServiceDep
) -> UserSkillDetailView:
    return await service.set_enabled(user_id, skill_id, True, context_from_request(request))


@skills_router.post(
    "/{skill_id}/disable",
    response_model=UserSkillDetailView,
    status_code=status.HTTP_200_OK,
    summary="Disable a skill so that no video uses it",
    dependencies=WRITE_LIMIT,
)
async def disable_skill(
    skill_id: UUID, request: Request, user_id: CurrentUserIdDep, service: UserSkillsServiceDep
) -> UserSkillDetailView:
    return await service.set_enabled(user_id, skill_id, False, context_from_request(request))


@skills_router.delete(
    "/{skill_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete one of your skills",
    dependencies=WRITE_LIMIT,
)
async def delete_skill(
    skill_id: UUID, request: Request, user_id: CurrentUserIdDep, service: UserSkillsServiceDep
) -> None:
    await service.delete(user_id, skill_id, context_from_request(request))


@skills_router.get(
    "/{skill_id}/export",
    response_model=None,
    response_class=Response,
    status_code=status.HTTP_200_OK,
    summary="Export a skill as a .zip archive in Claude's layout",
    dependencies=VALIDATE_LIMIT,
    responses={**ZIP_RESPONSE, **problem_responses(409)},
)
async def export_skill(
    skill_id: UUID,
    query: Annotated[ExportQuery, Query()],
    user_id: CurrentUserIdDep,
    service: UserSkillsServiceDep,
) -> Response:
    exported = await service.export(user_id, skill_id, query.version)
    return Response(
        content=exported.data,
        media_type=ZIP_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{exported.filename}"',
            "Cache-Control": "private, no-store",
        },
    )
