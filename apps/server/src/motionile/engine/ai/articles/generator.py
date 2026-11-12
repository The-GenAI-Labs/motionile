from dataclasses import dataclass
from typing import Final

import structlog

from motionile.engine.ai.articles.assemble import ArticleContext, AssembledArticle, assemble_article
from motionile.engine.ai.articles.models import (
    ARTICLE_GUARD_STAGE,
    ARTICLE_KEY,
    ARTICLE_STAGE,
    EXCERPT_CAP,
    ArticleAdjustment,
    ArticleDraft,
    ArticleOutput,
)
from motionile.engine.ai.articles.prompt import article_blocks
from motionile.engine.ai.captions.generator import InstructionsRefusedError, TextGuard, guarded_text, stage_context
from motionile.engine.ai.captions.models import CaptionLimits
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmClient, LlmTask
from motionile.engine.ai.material import PostMaterial
from motionile.engine.ai.ports import PromptStore
from motionile.engine.ai.prompts.canary import OutputScanner
from motionile.engine.ai.prompts.delimit import DataBoundary
from motionile.engine.ai.prompts.render import render_active
from motionile.engine.brand import BrandCopyRules

DEFAULT_ATTEMPTS: Final = 2
SCAN_SOURCE: Final = "article_output"

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ArticleRequest:
    material: PostMaterial
    limits: CaptionLimits
    context: CallContext
    tone: str | None = None
    instructions: str | None = None
    brand: BrandCopyRules | None = None


def written_parts(output: ArticleOutput) -> list[str]:
    parts = [output.title, output.excerpt, output.intro, *output.takeaways, *output.tags]
    for section in output.sections:
        parts.extend([section.heading, section.body])
    return parts


class ArticleGenerator:
    def __init__(
        self, llm: LlmClient, prompts: PromptStore, guard: TextGuard, *, max_attempts: int = DEFAULT_ATTEMPTS
    ) -> None:
        if max_attempts < 1:
            raise ValueError("at least one attempt is needed")
        self._llm = llm
        self._prompts = prompts
        self._guard = guard
        self._max_attempts = max_attempts

    async def generate(self, request: ArticleRequest) -> ArticleDraft:
        await self._check_instructions(request)
        system = render_active(await self._prompts.active(ARTICLE_KEY))
        scanner = OutputScanner(await self._prompts.all_active())
        context = ArticleContext(request.material, request.limits, request.limits.platform, brand=request.brand)
        excerpt_max = min(request.limits.caption_max, EXCERPT_CAP)
        previous: ArticleOutput | None = None
        assembled: AssembledArticle | None = None
        attempts = 0
        for attempt in range(self._max_attempts):
            attempts = attempt + 1
            blocks = article_blocks(
                request.material,
                request.limits,
                excerpt_max,
                tone=request.tone,
                instructions=request.instructions,
                boundary=DataBoundary.new(),
                brand=request.brand,
                previous=previous,
                issues=assembled.issues if assembled is not None else (),
            )
            call = LlmCall(
                task=LlmTask.ARTICLE,
                context=stage_context(request.context, ARTICLE_STAGE, f"attempt:{attempt}"),
                system_blocks=[system],
                user_blocks=blocks,
            )
            output = (await self._llm.generate(call, ArticleOutput)).output
            for part in written_parts(output):
                scanner.ensure_clean_text(part, source=SCAN_SOURCE)
            assembled = assemble_article(output, context)
            previous = output
            if not assembled.issues:
                break
        if assembled is None:
            raise RuntimeError("no article attempt ran")
        return self._finish(assembled.draft, attempts)

    async def _check_instructions(self, request: ArticleRequest) -> None:
        text = guarded_text(request.tone, request.instructions, request.brand)
        if text is None:
            return
        verdict = await self._guard.check(
            text, stage_context(request.context, ARTICLE_GUARD_STAGE, "guard"), "instructions"
        )
        if not verdict.allowed and verdict.code is not None:
            raise InstructionsRefusedError(verdict.code)

    @staticmethod
    def _finish(draft: ArticleDraft, attempts: int) -> ArticleDraft:
        if attempts > 1:
            logger.info("articles.regenerated", platform=draft.platform, attempts=attempts)
            return draft.model_copy(update={"adjustments": [ArticleAdjustment.REGENERATED, *draft.adjustments]})
        return draft
