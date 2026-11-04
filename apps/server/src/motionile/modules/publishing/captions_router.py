from fastapi import APIRouter, Depends, status

from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.publishing.captions_dependencies import ArticleServiceDep, CaptionServiceDep
from motionile.modules.publishing.captions_material import JobRef
from motionile.modules.publishing.captions_schemas import (
    ArticleDraftView,
    ArticleGenerateRequest,
    ArticleHtmlView,
    ArticleRenderRequest,
    CaptionDraftView,
    CaptionGenerateRequest,
)
from motionile.modules.publishing.dependencies import CurrentUserIdDep

captions_router = APIRouter(
    prefix="/publishing",
    tags=["publishing"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED),
)
GENERATE_LIMIT = [Depends(rate_limit("publishing.generate"))]
RENDER_LIMIT = [Depends(rate_limit("publishing.render"))]


@captions_router.post(
    "/captions",
    response_model=CaptionDraftView,
    status_code=status.HTTP_200_OK,
    summary="Write the title, caption and hashtags of a finished video for one platform within its limits",
    dependencies=GENERATE_LIMIT,
    responses=problem_responses(404, 422, 503),
)
async def generate_caption(
    body: CaptionGenerateRequest, user_id: CurrentUserIdDep, service: CaptionServiceDep
) -> CaptionDraftView:
    draft = await service.generate(
        JobRef(user_id, body.job_id, body.publication_id),
        body.platform,
        {"tone": body.tone} if body.tone else None,
        body.instructions,
    )
    return CaptionDraftView.of(draft)


@captions_router.post(
    "/articles",
    response_model=ArticleDraftView,
    status_code=status.HTTP_200_OK,
    summary="Write the article that accompanies a finished video for one blogging platform",
    dependencies=GENERATE_LIMIT,
    responses=problem_responses(404, 422, 503),
)
async def generate_article(
    body: ArticleGenerateRequest, user_id: CurrentUserIdDep, service: ArticleServiceDep
) -> ArticleDraftView:
    draft = await service.generate(
        JobRef(user_id, body.job_id, body.publication_id), body.platform, body.instructions, tone=body.tone
    )
    return ArticleDraftView.of(draft)


@captions_router.post(
    "/articles/render",
    response_model=ArticleHtmlView,
    status_code=status.HTTP_200_OK,
    summary="Render edited article Markdown to sanitized HTML",
    dependencies=RENDER_LIMIT,
    responses=problem_responses(422),
)
async def render_article(
    body: ArticleRenderRequest, _user_id: CurrentUserIdDep, service: ArticleServiceDep
) -> ArticleHtmlView:
    return ArticleHtmlView(html=await service.render(body.markdown))
