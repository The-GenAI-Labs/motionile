from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, status

from motionile.core.dependencies import CursorCodecDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.core.schemas import PageQuery
from motionile.engine.ai.job_options import SLUG_PATTERN
from motionile.modules.access import SkillsManageDep
from motionile.modules.auth import enforce_csrf
from motionile.modules.skills.dependencies import ReviewServiceDep, SkillsAdminDep, SkillsServiceDep
from motionile.modules.skills.schemas import ReseedView, SkillDetailView, SkillListQuery, SkillPage
from motionile.modules.skills.user_schemas import FlaggedPage, OverrideRequest, OverrideView
from motionile.modules.skills.user_views import flagged_view

MAX_SLUG_LENGTH = 64

SkillSlug = Annotated[str, Path(pattern=SLUG_PATTERN, max_length=MAX_SLUG_LENGTH)]

admin_skills_router = APIRouter(
    prefix="/admin/skills",
    tags=["admin-skills"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 403, 404, 422),
)


@admin_skills_router.get(
    "",
    response_model=SkillPage,
    status_code=status.HTTP_200_OK,
    summary="List the system skills with their version and embedding status, never their text",
)
async def list_system_skills(
    query: Annotated[SkillListQuery, Query()],
    _: SkillsManageDep,
    service: SkillsServiceDep,
    cursors: CursorCodecDep,
) -> SkillPage:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    listing = await service.list_skills(query.layer, cursor, query.limit)
    return SkillPage(
        items=listing.items,
        next_cursor=cursors.encode(listing.next_cursor) if listing.next_cursor is not None else None,
    )


@admin_skills_router.post(
    "/reseed",
    response_model=ReseedView,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Synchronize the system skills with the shipped library; unchanged skills are left alone",
    responses=problem_responses(500, 502),
    dependencies=[Depends(rate_limit("skills.write"))],
)
async def reseed_system_skills(admin: SkillsAdminDep, service: SkillsServiceDep) -> ReseedView:
    return await service.reseed(admin.user_id, admin.context)


@admin_skills_router.get(
    "/flagged",
    response_model=FlaggedPage,
    status_code=status.HTTP_200_OK,
    summary="List the user skill versions the scanner flagged, with their reasons and the text of the user skill",
)
async def list_flagged_skill_versions(
    query: Annotated[PageQuery, Query()],
    admin: SkillsAdminDep,
    service: ReviewServiceDep,
    cursors: CursorCodecDep,
) -> FlaggedPage:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    listing = await service.flagged(admin.user_id, cursor, query.limit, admin.context)
    return FlaggedPage(
        items=[flagged_view(item) for item in listing.items],
        next_cursor=cursors.encode(listing.next_cursor) if listing.next_cursor is not None else None,
    )


@admin_skills_router.post(
    "/versions/{version_id}/override",
    response_model=OverrideView,
    status_code=status.HTTP_200_OK,
    summary="Release a flagged user skill version after review; the reason is recorded in the audit log",
    responses=problem_responses(409),
    dependencies=[Depends(rate_limit("skills.write"))],
)
async def override_skill_version(
    version_id: UUID, body: OverrideRequest, admin: SkillsAdminDep, service: ReviewServiceDep
) -> OverrideView:
    return await service.override(admin.user_id, version_id, body.reason, admin.context)


@admin_skills_router.get(
    "/{slug}",
    response_model=SkillDetailView,
    status_code=status.HTTP_200_OK,
    summary="Read a system skill with its version history, never its text",
)
async def get_system_skill(slug: SkillSlug, _: SkillsManageDep, service: SkillsServiceDep) -> SkillDetailView:
    return await service.get_skill(slug)
