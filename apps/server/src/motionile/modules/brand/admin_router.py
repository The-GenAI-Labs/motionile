from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request, status

from motionile.core.errors import UnauthorizedError, problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.engine.ai.job_options import SLUG_PATTERN
from motionile.modules.access import BrandFontsManageDep
from motionile.modules.audit import AuditContext, context_from_request
from motionile.modules.auth import enforce_csrf
from motionile.modules.brand.dependencies import BrandFontAdminDep
from motionile.modules.brand.schemas import AdminBrandFontList, AdminBrandFontView, BrandFontUpdateRequest

brand_admin_router = APIRouter(
    prefix="/admin/brand/fonts",
    tags=["admin-brand"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 403, 404, 422),
)
MANAGE_LIMIT = [Depends(rate_limit("fonts.manage"))]

FontKey = Annotated[str, Path(pattern=SLUG_PATTERN, max_length=64)]


@dataclass(frozen=True, slots=True)
class AdminCall:
    actor_id: UUID
    context: AuditContext


def admin_call(request: Request, principal: BrandFontsManageDep) -> AdminCall:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return AdminCall(principal.user_id, context_from_request(request))


AdminCallDep = Annotated[AdminCall, Depends(admin_call)]


@brand_admin_router.get(
    "",
    response_model=AdminBrandFontList,
    status_code=status.HTTP_200_OK,
    summary="List every font in the brand library with its licence record",
)
async def list_font_library(_: BrandFontsManageDep, fonts: BrandFontAdminDep) -> AdminBrandFontList:
    return await fonts.list_fonts()


@brand_admin_router.get(
    "/{key}",
    response_model=AdminBrandFontView,
    status_code=status.HTTP_200_OK,
    summary="Get one font of the brand library",
)
async def get_font_library_entry(key: FontKey, _: BrandFontsManageDep, fonts: BrandFontAdminDep) -> AdminBrandFontView:
    return await fonts.get_font(key)


@brand_admin_router.patch(
    "/{key}",
    response_model=AdminBrandFontView,
    status_code=status.HTTP_200_OK,
    summary="Enable, disable, reorder or correct the licence record of a font",
    dependencies=MANAGE_LIMIT,
)
async def update_font_library_entry(
    key: FontKey, body: BrandFontUpdateRequest, call: AdminCallDep, fonts: BrandFontAdminDep
) -> AdminBrandFontView:
    return await fonts.update_font(call.actor_id, key, body, call.context)
