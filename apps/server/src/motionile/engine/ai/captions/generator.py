from dataclasses import dataclass
from typing import Final, Protocol

import structlog

from motionile.engine.ai.captions.brand import brand_guard_text
from motionile.engine.ai.captions.fit import FitContext, FitResult, fit_output
from motionile.engine.ai.captions.models import (
    CAPTION_GUARD_STAGE,
    CAPTION_KEY,
    CAPTION_STAGE,
    Adjustment,
    CaptionDraft,
    CaptionLimits,
    CaptionOutput,
)
from motionile.engine.ai.captions.profiles import profile_for
from motionile.engine.ai.captions.prompt import caption_blocks
from motionile.engine.ai.guardrails.decision import GuardResult
from motionile.engine.ai.guardrails.policy import PolicyCode
from motionile.engine.ai.guardrails.rules import InputKind
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmClient, LlmTask
from motionile.engine.ai.material import PostMaterial
from motionile.engine.ai.ports import PromptStore
from motionile.engine.ai.post_blocks import instruction_text
from motionile.engine.ai.prompts.canary import OutputScanner
from motionile.engine.ai.prompts.delimit import DataBoundary
from motionile.engine.ai.prompts.render import render_active
from motionile.engine.brand import BrandCopyRules

DEFAULT_ATTEMPTS: Final = 3
GUARD_KIND: Final[InputKind] = "instructions"
SCAN_SOURCE: Final = "caption_output"

logger = structlog.get_logger(__name__)


class TextGuard(Protocol):
    async def check(self, text: str, context: CallContext, kind: InputKind) -> GuardResult: ...


class InstructionsRefusedError(Exception):
    def __init__(self, code: PolicyCode) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True, slots=True)
class CaptionRequest:
    material: PostMaterial
    limits: CaptionLimits
    context: CallContext
    tone: str | None = None
    instructions: str | None = None
    brand: BrandCopyRules | None = None


def guarded_text(tone: str | None, instructions: str | None, brand: BrandCopyRules | None) -> str | None:
    parts = [instruction_text(tone, instructions), brand_guard_text(brand)]
    text = "\n".join(part for part in parts if part)
    return text or None


def stage_context(context: CallContext, stage: str, suffix: str) -> CallContext:
    return CallContext(
        user_id=context.user_id, job_id=context.job_id, stage=stage, call_key=f"{context.call_key}:{suffix}"
    )


def spoken_parts(output: CaptionOutput) -> list[str]:
    parts = [output.caption, *output.hashtags, *(chapter.title for chapter in output.chapters)]
    if output.title is not None:
        parts.append(output.title)
    return parts


class CaptionGenerator:
    def __init__(
        self, llm: LlmClient, prompts: PromptStore, guard: TextGuard, *, max_attempts: int = DEFAULT_ATTEMPTS
    ) -> None:
        if max_attempts < 1:
            raise ValueError("at least one attempt is needed")
        self._llm = llm
        self._prompts = prompts
        self._guard = guard
        self._max_attempts = max_attempts

    async def generate(self, request: CaptionRequest) -> CaptionDraft:
        await self._check_instructions(request)
        prompt = await self._prompts.active(CAPTION_KEY)
        system = render_active(prompt)
        scanner = OutputScanner(await self._prompts.all_active())
        fit_context = FitContext(
            request.material, request.limits, profile_for(request.limits.platform), brand=request.brand
        )
        previous: CaptionOutput | None = None
        result: FitResult | None = None
        attempts = 0
        for attempt in range(self._max_attempts):
            attempts = attempt + 1
            output = await self._ask(request, system, fit_context, previous, result, attempt)
            self._scan(scanner, output)
            result = fit_output(output, fit_context)
            previous = output
            if not result.issues:
                break
        if result is None:
            raise RuntimeError("no caption attempt ran")
        return self._finish(result, attempts=attempts)

    async def _check_instructions(self, request: CaptionRequest) -> None:
        text = guarded_text(request.tone, request.instructions, request.brand)
        if text is None:
            return
        verdict = await self._guard.check(
            text, stage_context(request.context, CAPTION_GUARD_STAGE, "guard"), GUARD_KIND
        )
        if not verdict.allowed and verdict.code is not None:
            raise InstructionsRefusedError(verdict.code)

    async def _ask(  # noqa: PLR0913, PLR0917
        self,
        request: CaptionRequest,
        system: str,
        fit_context: FitContext,
        previous: CaptionOutput | None,
        result: FitResult | None,
        attempt: int,
    ) -> CaptionOutput:
        blocks = caption_blocks(
            request.material,
            request.limits,
            fit_context.profile,
            tone=request.tone,
            instructions=request.instructions,
            boundary=DataBoundary.new(),
            brand=request.brand,
            previous=previous,
            issues=result.issues if result is not None else (),
        )
        call = LlmCall(
            task=LlmTask.CAPTION,
            context=stage_context(request.context, CAPTION_STAGE, f"attempt:{attempt}"),
            system_blocks=[system],
            user_blocks=blocks,
        )
        return (await self._llm.generate(call, CaptionOutput)).output

    @staticmethod
    def _scan(scanner: OutputScanner, output: CaptionOutput) -> None:
        for part in spoken_parts(output):
            scanner.ensure_clean_text(part, source=SCAN_SOURCE)

    @staticmethod
    def _finish(result: FitResult, *, attempts: int) -> CaptionDraft:
        draft = result.draft
        if attempts > 1:
            logger.info("captions.regenerated", platform=draft.platform, attempts=attempts)
            return draft.model_copy(update={"adjustments": [Adjustment.REGENERATED, *draft.adjustments]})
        return draft
