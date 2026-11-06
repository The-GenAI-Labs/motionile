from typing import Annotated, Final

from fastapi import Depends, Request

from motionile.core.dependencies import ResourcesDep
from motionile.core.security.rbac import Principal
from motionile.modules.access import SafetyReviewDep, SafetySettingsDep
from motionile.modules.audit import context_from_request
from motionile.modules.safety.admin_service import Reviewer, SafetyAdmin
from motionile.modules.safety.factory import safety_admin_for, safety_service_for
from motionile.modules.safety.service import SafetyService

SETTINGS_PERMISSION: Final = "safety.settings"


def reviewer_of(request: Request, principal: Principal) -> Reviewer:
    return Reviewer(
        user_id=principal.user_id,
        can_resolve_restricted=principal.has_permission(SETTINGS_PERMISSION),
        context=context_from_request(request),
    )


def current_reviewer(request: Request, principal: SafetyReviewDep) -> Reviewer:
    return reviewer_of(request, principal)


def current_settings_editor(request: Request, principal: SafetySettingsDep) -> Reviewer:
    return reviewer_of(request, principal)


def get_safety_admin(resources: ResourcesDep) -> SafetyAdmin:
    return safety_admin_for(resources)


def get_safety_service(resources: ResourcesDep) -> SafetyService:
    return safety_service_for(None, resources)


ReviewerDep = Annotated[Reviewer, Depends(current_reviewer)]
SettingsEditorDep = Annotated[Reviewer, Depends(current_settings_editor)]
SafetyAdminDep = Annotated[SafetyAdmin, Depends(get_safety_admin)]
SafetyServiceDep = Annotated[SafetyService, Depends(get_safety_service)]
