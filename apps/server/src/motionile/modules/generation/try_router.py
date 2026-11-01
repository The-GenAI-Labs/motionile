from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse

from motionile.core.dependencies import DatabaseDep
from motionile.core.errors import problem_responses
from motionile.core.idempotency import IdempotencyGuard, idempotent, read_key
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.audit import context_from_request
from motionile.modules.auth import enforce_csrf
from motionile.modules.generation.dependencies import CurrentUserIdDep, GenerationServiceDep
from motionile.modules.generation.schemas import JobView, SkillTryRequest

TRY_SCOPE = "skills.try"

skills_try_router = APIRouter(
    prefix="/skills",
    tags=["skills"],
    dependencies=[Depends(enforce_csrf)],
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED),
)


@skills_try_router.post(
    "/{skill_id}/try",
    response_model=JobView,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Try one of your skills on a 10 second preview video at the fixed preview price",
    dependencies=[Depends(rate_limit("skills.try"))],
    responses=problem_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_402_PAYMENT_REQUIRED,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
    ),
)
async def try_skill(  # noqa: PLR0913, PLR0917
    skill_id: UUID,
    body: SkillTryRequest,
    request: Request,
    user_id: CurrentUserIdDep,
    database: DatabaseDep,
    service: GenerationServiceDep,
    guard: Annotated[IdempotencyGuard, Depends(idempotent(TRY_SCOPE))],
) -> JSONResponse:
    async with database.transaction() as session:
        view = await service.try_skill(
            session, user_id, skill_id, body, read_key(request), context_from_request(request)
        )
    return await guard.respond(view, status_code=status.HTTP_202_ACCEPTED, headers={"Location": f"/v1/jobs/{view.id}"})
