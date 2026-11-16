from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.access import RequirePermission
from motionile.modules.auth import enforce_csrf
from motionile.modules.media.scene_media_dependencies import MediaUsageServiceDep
from motionile.modules.media.scene_media_schemas import MediaUsageQuery, MediaUsageView

MEDIA_USAGE_PERMISSION = "media.usage.read"

media_usage_router = APIRouter(
    prefix="/admin/media",
    tags=["admin-media"],
    dependencies=[
        Depends(enforce_csrf),
        Depends(rate_limit("api.default")),
        Depends(RequirePermission(MEDIA_USAGE_PERMISSION)),
    ],
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
)


@media_usage_router.get(
    "/usage",
    response_model=MediaUsageView,
    status_code=status.HTTP_200_OK,
    summary="Count generated images and stock searches with their provider cost",
    responses=problem_responses(status.HTTP_422_UNPROCESSABLE_CONTENT),
)
async def get_media_usage(query: Annotated[MediaUsageQuery, Query()], service: MediaUsageServiceDep) -> MediaUsageView:
    return await service.usage(query.days)
