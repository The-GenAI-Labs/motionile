from uuid import UUID

from fastapi import APIRouter, Depends, status

from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.media.dependencies import CurrentUserIdDep
from motionile.modules.media.scene_media_dependencies import SceneMediaServiceDep
from motionile.modules.media.scene_media_schemas import JobMediaView

scene_media_router = APIRouter(
    prefix="/jobs",
    tags=["media"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED, status.HTTP_404_NOT_FOUND),
)


@scene_media_router.get(
    "/{job_id}/media",
    response_model=JobMediaView,
    status_code=status.HTTP_200_OK,
    summary="List the scene media of one of your jobs with its sources and credits",
)
async def list_job_media(job_id: UUID, user_id: CurrentUserIdDep, service: SceneMediaServiceDep) -> JobMediaView:
    return await service.job_media(user_id, job_id)
