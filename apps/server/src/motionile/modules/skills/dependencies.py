from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import UnauthorizedError
from motionile.core.resources import Resources
from motionile.modules.access import SkillsManageDep
from motionile.modules.audit import AuditContext, context_from_request
from motionile.modules.auth import CurrentPrincipalDep
from motionile.modules.skills.factory import build_review_service, build_skills_service, build_user_skills_service
from motionile.modules.skills.review_service import SkillReviewService
from motionile.modules.skills.service import SkillsService
from motionile.modules.skills.tasks import defer_scan
from motionile.modules.skills.user_service import UserSkillsService


@dataclass(frozen=True, slots=True)
class SkillsAdmin:
    user_id: UUID
    context: AuditContext


def get_skills_service(resources: ResourcesDep) -> SkillsService:
    return build_skills_service(resources)


def user_skills_service_for(resources: Resources) -> UserSkillsService:
    return build_user_skills_service(resources, defer_scan)


def get_user_skills_service(resources: ResourcesDep) -> UserSkillsService:
    return user_skills_service_for(resources)


def get_review_service(resources: ResourcesDep) -> SkillReviewService:
    return build_review_service(resources)


def get_current_user_id(principal: CurrentPrincipalDep) -> UUID:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return principal.user_id


def skills_admin(request: Request, principal: SkillsManageDep) -> SkillsAdmin:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return SkillsAdmin(principal.user_id, context_from_request(request))


SkillsServiceDep = Annotated[SkillsService, Depends(get_skills_service)]
SkillsAdminDep = Annotated[SkillsAdmin, Depends(skills_admin)]
UserSkillsServiceDep = Annotated[UserSkillsService, Depends(get_user_skills_service)]
ReviewServiceDep = Annotated[SkillReviewService, Depends(get_review_service)]
CurrentUserIdDep = Annotated[UUID, Depends(get_current_user_id)]
