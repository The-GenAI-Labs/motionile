from uuid import UUID

from fastapi import APIRouter, Depends, status

from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.generation.dependencies import CurrentUserIdDep, FeedbackServiceDep
from motionile.modules.generation.feedback_schemas import FeedbackRequest
from motionile.modules.generation.schemas import FeedbackView

feedback_router = APIRouter(
    prefix="/jobs",
    tags=["jobs"],
    dependencies=[Depends(enforce_csrf)],
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED),
)


@feedback_router.post(
    "/{job_id}/feedback",
    response_model=FeedbackView,
    status_code=status.HTTP_200_OK,
    summary="Rate one of your finished videos; sending it again replaces your earlier feedback",
    dependencies=[Depends(rate_limit("feedback.write"))],
    responses=problem_responses(
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_503_SERVICE_UNAVAILABLE,
    ),
)
async def submit_feedback(
    job_id: UUID, body: FeedbackRequest, user_id: CurrentUserIdDep, service: FeedbackServiceDep
) -> FeedbackView:
    return await service.submit(user_id, job_id, body)


@feedback_router.get(
    "/{job_id}/feedback",
    response_model=FeedbackView,
    status_code=status.HTTP_200_OK,
    summary="Get the feedback you left on one of your videos",
    dependencies=[Depends(rate_limit("api.default"))],
    responses=problem_responses(status.HTTP_404_NOT_FOUND),
)
async def get_feedback(job_id: UUID, user_id: CurrentUserIdDep, service: FeedbackServiceDep) -> FeedbackView:
    return await service.get(user_id, job_id)
