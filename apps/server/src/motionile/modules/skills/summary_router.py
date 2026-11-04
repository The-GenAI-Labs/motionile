from typing import Annotated, Final
from uuid import UUID

from fastapi import APIRouter, Depends, Path, status

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.core.resources import Resources
from motionile.engine.ai.job_options import SLUG_PATTERN
from motionile.engine.ai.skills.summary import SkillSummarizer
from motionile.modules.access import SkillsManageDep
from motionile.modules.audit import record
from motionile.modules.auth import enforce_csrf
from motionile.modules.skills.ai_wiring import llm_client_for, prompts_for
from motionile.modules.skills.dependencies import SkillsAdminDep
from motionile.modules.skills.summary_repository import SqlSummaryRepository
from motionile.modules.skills.summary_service import (
    PublicSummaryService,
    PublicSummaryUpdateRequest,
    PublicSummaryView,
)

MAX_SLUG_LENGTH: Final = 64

SkillSlug = Annotated[str, Path(pattern=SLUG_PATTERN, max_length=MAX_SLUG_LENGTH)]


def public_summary_service_for(resources: Resources) -> PublicSummaryService:
    return PublicSummaryService(resources.database.transaction, SqlSummaryRepository, resources.clock, record)


def summarizer_for(resources: Resources) -> SkillSummarizer:
    return SkillSummarizer(llm_client_for(resources), prompts_for(resources))


def get_public_summary_service(resources: ResourcesDep) -> PublicSummaryService:
    return public_summary_service_for(resources)


PublicSummaryServiceDep = Annotated[PublicSummaryService, Depends(get_public_summary_service)]

skill_summaries_admin_router = APIRouter(
    prefix="/admin/skills",
    tags=["admin-skills"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 403, 404, 422),
)


@skill_summaries_admin_router.get(
    "/{slug}/versions/{version_id}/public-summary",
    response_model=PublicSummaryView,
    status_code=status.HTTP_200_OK,
    summary="Read the public summary of a system skill version and whether it was reviewed",
)
async def get_public_summary(
    slug: SkillSlug, version_id: UUID, _: SkillsManageDep, service: PublicSummaryServiceDep
) -> PublicSummaryView:
    return await service.get(slug, version_id)


@skill_summaries_admin_router.patch(
    "/{slug}/versions/{version_id}/public-summary",
    response_model=PublicSummaryView,
    status_code=status.HTTP_200_OK,
    summary="Edit and approve the public summary of a system skill version",
    dependencies=[Depends(rate_limit("skills.write"))],
)
async def review_public_summary(
    slug: SkillSlug,
    version_id: UUID,
    body: PublicSummaryUpdateRequest,
    admin: SkillsAdminDep,
    service: PublicSummaryServiceDep,
) -> PublicSummaryView:
    return await service.review(slug, version_id, body, admin.user_id, admin.context)
