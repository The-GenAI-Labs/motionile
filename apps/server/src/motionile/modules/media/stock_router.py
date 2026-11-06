from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.media.dependencies import CurrentUserIdDep
from motionile.modules.media.scene_media_dependencies import StockSearchServiceDep
from motionile.modules.media.scene_media_schemas import (
    StockResolveRequest,
    StockResolveResponse,
    StockSearchQuery,
    StockSearchResult,
)

stock_router = APIRouter(
    prefix="/media/stock",
    tags=["media"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("media.search"))],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_503_SERVICE_UNAVAILABLE,
    ),
)


@stock_router.get(
    "/search",
    response_model=StockSearchResult,
    status_code=status.HTTP_200_OK,
    summary="Search licensed stock photos and clips; show the attribution links with the results",
)
async def search_stock_media(
    query: Annotated[StockSearchQuery, Query()], user_id: CurrentUserIdDep, service: StockSearchServiceDep
) -> StockSearchResult:
    return await service.search(user_id, query)


@stock_router.post(
    "/resolve",
    response_model=StockResolveResponse,
    status_code=status.HTTP_200_OK,
    summary="Check that a stock item can be used before selecting it for a scene",
    responses=problem_responses(status.HTTP_404_NOT_FOUND),
)
async def resolve_stock_media(
    body: StockResolveRequest, user_id: CurrentUserIdDep, service: StockSearchServiceDep
) -> StockResolveResponse:
    return await service.resolve(user_id, body)
