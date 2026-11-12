from dataclasses import dataclass
from typing import Final

from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmClient, LlmError, LlmTask
from motionile.engine.ai.llm.outputs import MediaQueryPlan
from motionile.engine.ai.ports import PromptStore
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.prompts.render import PromptRenderError, render_active
from motionile.engine.media.likeness import rule_reasons
from motionile.engine.media.policy import MAX_MOOD_CHARACTERS, clean_text, palette_line, scene_description
from motionile.engine.media.ports import QueryRequest

QUERY_PROMPT_KEY: Final = "media.query"
MAX_NARRATION_CHARACTERS: Final = 4_000
GENERATION_PROMPT_CLOSING: Final = "No text, letters, numbers, logos, watermarks, signs or people."


class QueryUnavailableError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class WrittenQueries:
    stock_query: str | None
    generation_prompt: str | None
    needs_people: bool


def query_context(request: QueryRequest) -> str:
    lines = [
        f"language: {request.language}",
        f"videoType: {request.video_type}",
        f"promotional: {'true' if request.promotional else 'false'}",
        f"aspects: {', '.join(request.media.aspects)}",
    ]
    colours = palette_line(request.palette)
    if colours is not None:
        lines.append(f"palette: {colours.removeprefix('Colour palette: ').removesuffix('.')}")
    return "\n".join(lines)


def media_request_text(request: QueryRequest) -> str:
    media = request.media
    lines = [f"role: {media.role}", f"description: {scene_description(media)}"]
    if media.mood is not None:
        lines.append(f"mood: {clean_text(media.mood, MAX_MOOD_CHARACTERS)}")
    lines.append(f"altText: {media.alt_text}")
    return "\n".join(lines)


def prompt_description(generation_prompt: str) -> str:
    return generation_prompt.strip().removesuffix(GENERATION_PROMPT_CLOSING).rstrip()


def accepted_prompt(generation_prompt: str) -> str | None:
    description = prompt_description(generation_prompt)
    if not description or rule_reasons(description):
        return None
    return description


def accepted_queries(plan: MediaQueryPlan) -> WrittenQueries:
    stock = plan.stock_query if not rule_reasons(plan.stock_query) else None
    prompt = accepted_prompt(plan.generation_prompt)
    return WrittenQueries(stock_query=stock, generation_prompt=prompt, needs_people=plan.needs_people)


class LlmQueryWriter:
    def __init__(
        self,
        llm: LlmClient,
        prompts: PromptStore,
        *,
        task: LlmTask = LlmTask.ROUTE,
        prompt_key: str = QUERY_PROMPT_KEY,
    ) -> None:
        self._llm = llm
        self._prompts = prompts
        self._task = task
        self._prompt_key = prompt_key

    async def plan(self, request: QueryRequest, context: CallContext) -> MediaQueryPlan:
        try:
            system = render_active(await self._prompts.active(self._prompt_key))
        except PromptRenderError:
            raise QueryUnavailableError("query_prompt_unavailable") from None
        boundary = DataBoundary.new()
        blocks = [
            delimit("context", query_context(request), boundary=boundary),
            delimit("media_request", media_request_text(request), boundary=boundary),
        ]
        if request.narration:
            blocks.append(delimit("narration", request.narration[:MAX_NARRATION_CHARACTERS], boundary=boundary))
        call = LlmCall(task=self._task, context=context, system_blocks=[system], user_blocks=blocks)
        try:
            return (await self._llm.generate(call, MediaQueryPlan)).output
        except LlmError as error:
            raise QueryUnavailableError(error.code.value) from None
