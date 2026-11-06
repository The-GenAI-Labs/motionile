import asyncio

from fastapi import APIRouter, Depends, Response, status

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.engine.ai.formats import FORMAT_SLUGS
from motionile.engine.ai.ports import SkillLayer
from motionile.engine.ai.skills import shipped_format_specs
from motionile.modules.skills.factory import build_skill_catalog
from motionile.modules.skills.format_schemas import FormatListView, FormatSummary

FORMATS_CACHE_CONTROL = "public, max-age=300"

formats_router = APIRouter(
    prefix="/formats",
    tags=["formats"],
    dependencies=[Depends(rate_limit("catalog.read"))],
    responses=problem_responses(429),
)


@formats_router.get(
    "",
    response_model=FormatListView,
    status_code=status.HTTP_200_OK,
    summary="List the video types with their durations, aspects and type-specific fields",
)
async def list_formats(resources: ResourcesDep, response: Response) -> FormatListView:
    specs = await asyncio.to_thread(shipped_format_specs)
    served = await build_skill_catalog(resources).by_slugs(list(FORMAT_SLUGS))
    enabled = {summary.slug for summary in served if summary.layer is SkillLayer.FORMAT}
    response.headers["Cache-Control"] = FORMATS_CACHE_CONTROL
    return FormatListView(
        items=[FormatSummary.of(specs[slug]) for slug in FORMAT_SLUGS if slug in enabled and slug in specs]
    )
