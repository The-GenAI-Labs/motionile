from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status

from motionile.core.dependencies import CursorCodecDep
from motionile.core.errors import UnauthorizedError, problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.access import RuntimeAssetsManageDep
from motionile.modules.audit import AuditContext, context_from_request
from motionile.modules.auth import enforce_csrf
from motionile.modules.runtime_assets.dependencies import RuntimeAssetServiceDep
from motionile.modules.runtime_assets.repository import RuntimeAssetFilter
from motionile.modules.runtime_assets.schemas import (
    RuntimeAssetListQuery,
    RuntimeAssetPage,
    RuntimeAssetUpdateRequest,
    RuntimeAssetView,
)
from motionile.modules.runtime_assets.upload import RUNTIME_ASSET_UPLOAD_OPENAPI, read_runtime_asset_upload

runtime_assets_admin_router = APIRouter(
    prefix="/admin/runtime-assets",
    tags=["admin-runtime-assets"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 403, 404, 413, 422),
)
WRITE_LIMIT = [Depends(rate_limit("runtime_assets.manage"))]
UPLOAD_LIMITS = [Depends(rate_limit("runtime_assets.manage")), Depends(rate_limit("media.upload"))]


@dataclass(frozen=True, slots=True)
class AdminCall:
    actor_id: UUID
    context: AuditContext


def admin_call(request: Request, principal: RuntimeAssetsManageDep) -> AdminCall:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return AdminCall(principal.user_id, context_from_request(request))


AdminCallDep = Annotated[AdminCall, Depends(admin_call)]


@runtime_assets_admin_router.get(
    "",
    response_model=RuntimeAssetPage,
    status_code=status.HTTP_200_OK,
    summary="List curated runtime assets, newest first",
)
async def list_runtime_assets(
    query: Annotated[RuntimeAssetListQuery, Query()],
    _: RuntimeAssetsManageDep,
    cursors: CursorCodecDep,
    service: RuntimeAssetServiceDep,
) -> RuntimeAssetPage:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    listing = await service.list_assets(RuntimeAssetFilter(query.kind, query.enabled), cursor, query.limit)
    return RuntimeAssetPage(
        items=listing.items,
        next_cursor=cursors.encode(listing.next_cursor) if listing.next_cursor is not None else None,
    )


@runtime_assets_admin_router.get(
    "/{asset_id}",
    response_model=RuntimeAssetView,
    status_code=status.HTTP_200_OK,
    summary="Get a curated runtime asset with its licence record",
)
async def get_runtime_asset(
    asset_id: UUID, _: RuntimeAssetsManageDep, service: RuntimeAssetServiceDep
) -> RuntimeAssetView:
    return await service.get(asset_id)


@runtime_assets_admin_router.post(
    "",
    response_model=RuntimeAssetView,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a curated Lottie, GLB, texture or environment map; it is scanned, checked and starts disabled",
    dependencies=UPLOAD_LIMITS,
    openapi_extra=RUNTIME_ASSET_UPLOAD_OPENAPI,
    responses=problem_responses(409, 503),
)
async def upload_runtime_asset(
    request: Request, call: AdminCallDep, service: RuntimeAssetServiceDep
) -> RuntimeAssetView:
    upload = await read_runtime_asset_upload(request, service.limits)
    return await service.upload(call.actor_id, upload, call.context)


@runtime_assets_admin_router.patch(
    "/{asset_id}",
    response_model=RuntimeAssetView,
    status_code=status.HTTP_200_OK,
    summary="Edit the description, tags or licence record of a runtime asset",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409),
)
async def update_runtime_asset(
    asset_id: UUID, body: RuntimeAssetUpdateRequest, call: AdminCallDep, service: RuntimeAssetServiceDep
) -> RuntimeAssetView:
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    return await service.update(call.actor_id, asset_id, changes, call.context)


@runtime_assets_admin_router.post(
    "/{asset_id}/enable",
    response_model=RuntimeAssetView,
    status_code=status.HTTP_200_OK,
    summary="Offer a runtime asset to scene generation and renders",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409),
)
async def enable_runtime_asset(asset_id: UUID, call: AdminCallDep, service: RuntimeAssetServiceDep) -> RuntimeAssetView:
    return await service.set_enabled(call.actor_id, asset_id, enabled=True, context=call.context)


@runtime_assets_admin_router.post(
    "/{asset_id}/disable",
    response_model=RuntimeAssetView,
    status_code=status.HTTP_200_OK,
    summary="Stop offering a runtime asset; finished videos are unaffected",
    dependencies=WRITE_LIMIT,
)
async def disable_runtime_asset(
    asset_id: UUID, call: AdminCallDep, service: RuntimeAssetServiceDep
) -> RuntimeAssetView:
    return await service.set_enabled(call.actor_id, asset_id, enabled=False, context=call.context)
