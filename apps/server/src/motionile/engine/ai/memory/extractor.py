from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol

import structlog

from motionile.engine.ai.guardrails.decision import GuardResult
from motionile.engine.ai.guardrails.rules import InputKind
from motionile.engine.ai.guardrails.sources import ActivePromptSource
from motionile.engine.ai.llm.metadata import CallMetadataKey
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmClient, LlmTask, ModelOutputInvalidError
from motionile.engine.ai.memory.extraction import MemoryCandidate, MemoryExtraction
from motionile.engine.ai.memory.filtering import ScreenResult, screen_candidates
from motionile.engine.ai.memory.models import UserText
from motionile.engine.ai.memory.prompt import (
    EXTRACT_FIXTURE,
    EXTRACT_KEY,
    GUARD_KIND_BY_SOURCE,
    bounded_texts,
    extraction_blocks,
)
from motionile.engine.ai.prompts.canary import OutputScanner
from motionile.engine.ai.prompts.delimit import DataBoundary
from motionile.engine.ai.prompts.render import render_active

logger = structlog.get_logger(__name__)

GUARD_STAGE: Final = "memory_guard"
EXTRACT_STAGE: Final = "memory_extract"


class TextGuard(Protocol):
    async def check(self, text: str, context: CallContext, kind: InputKind) -> GuardResult: ...


@dataclass(frozen=True, slots=True)
class ExtractionLimits:
    max_candidates: int
    max_length: int


@dataclass(frozen=True, slots=True)
class ExtractionRequest:
    texts: Sequence[UserText]
    limits: ExtractionLimits
    context: CallContext


def stage_context(context: CallContext, stage: str, suffix: str) -> CallContext:
    return CallContext(
        user_id=context.user_id, job_id=context.job_id, stage=stage, call_key=f"{context.call_key}:{suffix}"
    )


class MemoryExtractor:
    def __init__(self, llm: LlmClient, prompts: ActivePromptSource, guard: TextGuard) -> None:
        self._llm = llm
        self._prompts = prompts
        self._guard = guard

    async def extract(self, request: ExtractionRequest) -> ScreenResult:
        if request.limits.max_candidates <= 0:
            return ScreenResult(())
        allowed = await self._allowed(bounded_texts(request.texts), request.context)
        if not allowed:
            return ScreenResult(())
        prompt = await self._prompts.active(EXTRACT_KEY)
        call = LlmCall(
            task=LlmTask.ROUTE,
            context=stage_context(request.context, EXTRACT_STAGE, "extract"),
            system_blocks=[render_active(prompt)],
            user_blocks=extraction_blocks(
                allowed,
                max_candidates=request.limits.max_candidates,
                max_characters=request.limits.max_length,
                boundary=DataBoundary.new(),
            ),
            metadata={CallMetadataKey.FIXTURE.value: EXTRACT_FIXTURE},
        )
        candidates = await self._generate(call)
        result = screen_candidates(
            candidates,
            scanner=OutputScanner([prompt]),
            max_length=request.limits.max_length,
            limit=request.limits.max_candidates,
        )
        for reason, count in result.dropped.items():
            logger.info("memory.candidate_dropped", reason=reason.value, count=count)
        return result

    async def _allowed(self, texts: Sequence[UserText], context: CallContext) -> list[UserText]:
        allowed: list[UserText] = []
        for index, item in enumerate(texts):
            verdict = await self._guard.check(
                item.text,
                stage_context(context, GUARD_STAGE, f"guard:{index}"),
                GUARD_KIND_BY_SOURCE[item.source],
            )
            if verdict.allowed:
                allowed.append(item)
            else:
                logger.info(
                    "memory.text_refused", source=item.source, code=verdict.code.value if verdict.code else None
                )
        return allowed

    async def _generate(self, call: LlmCall) -> list[MemoryCandidate]:
        try:
            result = await self._llm.generate(call, MemoryExtraction)
        except ModelOutputInvalidError:
            logger.warning("memory.extraction_invalid")
            return []
        return list(result.output.candidates)
