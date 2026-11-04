from fastapi import APIRouter, Depends, status

from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.publishing.dependencies import CurrentUserIdDep
from motionile.modules.publishing.platform_catalog import PlatformListView
from motionile.modules.publishing.publication_dependencies import PlatformCatalogDep

publishing_platforms_router = APIRouter(
    prefix="/publishing",
    tags=["publishing"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401),
)


@publishing_platforms_router.get(
    "/platforms",
    response_model=PlatformListView,
    status_code=status.HTTP_200_OK,
    summary="List every platform with whether you can connect and publish to it right now",
)
async def list_platforms(user_id: CurrentUserIdDep, catalog: PlatformCatalogDep) -> PlatformListView:
    return await catalog.list_platforms(user_id)
