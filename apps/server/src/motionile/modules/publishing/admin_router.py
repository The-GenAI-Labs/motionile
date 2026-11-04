from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status

from motionile.core.errors import UnauthorizedError, problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.access import PublishingSpecsManageDep
from motionile.modules.audit import AuditContext, context_from_request
from motionile.modules.auth import enforce_csrf
from motionile.modules.publishing.dependencies import SpecsServiceDep
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.schemas import PlatformSpecList, PlatformSpecUpdateRequest, PlatformSpecView

publishing_admin_router = APIRouter(
    prefix="/admin/publishing",
    tags=["admin-publishing"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 403, 404, 422),
)


@dataclass(frozen=True, slots=True)
class AdminCall:
    actor_id: UUID
    context: AuditContext


def admin_call(request: Request, principal: PublishingSpecsManageDep) -> AdminCall:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return AdminCall(principal.user_id, context_from_request(request))


AdminCallDep = Annotated[AdminCall, Depends(admin_call)]


@publishing_admin_router.get(
    "/specs",
    response_model=PlatformSpecList,
    status_code=status.HTTP_200_OK,
    summary="List the platform specifications that limit publishing",
)
async def list_platform_specs(_: PublishingSpecsManageDep, service: SpecsServiceDep) -> PlatformSpecList:
    return await service.list_specs()


@publishing_admin_router.patch(
    "/specs/{platform}",
    response_model=PlatformSpecView,
    status_code=status.HTTP_200_OK,
    summary="Edit one platform specification with optimistic concurrency",
    description=(
        "Fields left out stay unchanged. Send null to clear an optional limit: titleMaxChars, hashtagMax, "
        "rateLimitPerDay, accountLimitPerDay or apiVersion. The version must match the current one."
    ),
    responses=problem_responses(409),
)
async def update_platform_spec(
    platform: Platform, body: PlatformSpecUpdateRequest, call: AdminCallDep, service: SpecsServiceDep
) -> PlatformSpecView:
    return await service.update_spec(platform, body, call.actor_id, call.context)
