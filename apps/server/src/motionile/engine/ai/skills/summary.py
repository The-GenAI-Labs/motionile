from dataclasses import dataclass
from typing import Annotated, Final

import structlog
from pydantic import Field

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.guardrails.sources import ActivePromptSource
from motionile.engine.ai.llm.metadata import CallMetadataKey
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmClient, LlmTask, ModelOutputInvalidError
from motionile.engine.ai.prompts.canary import OutputScanner
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.prompts.render import render_active

SUMMARY_PROMPT_KEY: Final = "skills.summary"
SUMMARY_FIXTURE: Final = "skills-summary"
SUMMARY_STAGE: Final = "skill_summary"
MAX_SUMMARY_CHARS: Final = 1500
MIN_SUMMARY_CHARS: Final = 40
MAX_ATTEMPTS: Final = 3
CODE_FENCE: Final = "```"
RETRY_NOTE: Final = (
    "The previous summary was rejected because it copied text, quoted instructions or included an example. "
    "Write a new summary entirely in your own words."
)

logger = structlog.get_logger(__name__)


class SkillSummaryOutput(AiModel):
    summary_md: Annotated[str, Field(min_length=1, max_length=MAX_SUMMARY_CHARS * 2)]


@dataclass(frozen=True, slots=True)
class SummarySource:
    slug: str
    name: str
    description: str
    body: str


class SummaryRejectedError(Exception):
    def __init__(self, slug: str) -> None:
        super().__init__(f"no acceptable public summary for {slug}")
        self.slug = slug


def summary_problem(summary: str, scanner: OutputScanner) -> str | None:
    text = summary.strip()
    if not MIN_SUMMARY_CHARS <= len(text) <= MAX_SUMMARY_CHARS:
        return "length"
    if CODE_FENCE in text or "<" in text:
        return "markup"
    if scanner.contains_canary(text):
        return "canary"
    if scanner.overlaps_instructions(text):
        return "verbatim"
    return None


def summary_context(source: SummarySource, retry: bool) -> str:
    lines = [f"skill: {source.slug}", f"name: {source.name}", f"description: {source.description}"]
    if retry:
        lines.append(RETRY_NOTE)
    return "\n".join(lines)


def summary_blocks(source: SummarySource, retry: bool, boundary: DataBoundary) -> list[str]:
    return [
        delimit("context", summary_context(source, retry), boundary=boundary),
        delimit(
            "reference_document", source.body, boundary=boundary, attributes={"id": source.slug, "source": "skill"}
        ),
    ]


class SkillSummarizer:
    def __init__(self, llm: LlmClient, prompts: ActivePromptSource) -> None:
        self._llm = llm
        self._prompts = prompts

    async def summarize(self, source: SummarySource, context: CallContext) -> str:
        prompt = await self._prompts.active(SUMMARY_PROMPT_KEY)
        scanner = OutputScanner([prompt], extra_texts=[source.body])
        for attempt in range(MAX_ATTEMPTS):
            call = LlmCall(
                task=LlmTask.ROUTE,
                context=CallContext(
                    user_id=context.user_id,
                    job_id=None,
                    stage=SUMMARY_STAGE,
                    call_key=f"{context.call_key}:{source.slug}:{attempt}",
                ),
                system_blocks=[render_active(prompt)],
                user_blocks=summary_blocks(source, retry=attempt > 0, boundary=DataBoundary.new()),
                metadata={CallMetadataKey.FIXTURE.value: SUMMARY_FIXTURE},
            )
            try:
                result = await self._llm.generate(call, SkillSummaryOutput)
            except ModelOutputInvalidError:
                logger.warning("skills.summary_invalid", slug=source.slug, attempt=attempt)
                continue
            problem = summary_problem(result.output.summary_md, scanner)
            if problem is None:
                return result.output.summary_md.strip()
            logger.info("skills.summary_rejected", slug=source.slug, attempt=attempt, problem=problem)
        raise SummaryRejectedError(source.slug)
