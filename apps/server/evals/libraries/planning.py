from typing import Final

from pydantic import BaseModel

from evals.library_datasets import LibraryCase
from evals.scripted_formats import fitted
from evals.scripted_plan import split_durations
from motionile.engine.ai.llm.models import LlmCall, LlmClient, LlmResult, LlmTask, LlmUsage
from motionile.engine.ai.storyboard import Storyboard, StoryboardScene

STYLE: Final = "minimal-dark"
MS_PER_SECOND: Final = 1000
PINNED_USAGE: Final = LlmUsage(
    provider="pinned",
    model="pinned/plan",
    input_tokens=0,
    output_tokens=0,
    cached_input_tokens=0,
    cost_micros_usd=0,
)


def pinned_storyboard(case: LibraryCase) -> Storyboard:
    duration_ms = case.duration_seconds * MS_PER_SECOND
    durations = split_durations([scene.words for scene in case.scenes], duration_ms)
    scenes = [
        StoryboardScene(
            id=f"scene-{position + 1}",
            position=position,
            goal=scene.goal,
            narration=scene.narration,
            visual_brief=scene.visual_brief,
            layout_notes=dict.fromkeys(case.aspects, "Keep every element inside the safe area."),
            visual_skills=[],
            key_terms=list(scene.key_terms),
            on_screen_text=list(scene.on_screen_text),
            target_duration_ms=duration,
        )
        for position, (scene, duration) in enumerate(zip(case.scenes, durations, strict=True))
    ]
    return Storyboard(
        title=case.query[:120],
        summary=f"A short explainer that answers: {case.query}"[:600],
        audience_level="beginner",
        language="en",
        target_duration_ms=duration_ms,
        aspects=list(case.aspects),
        style_skill=STYLE,
        scenes=scenes,
    )


class PinnedPlanLlm:
    def __init__(self, inner: LlmClient, storyboard: Storyboard) -> None:
        self._inner = inner
        self._storyboard = storyboard
        self.plans = 0

    async def generate[OutputT: BaseModel](self, call: LlmCall, output: type[OutputT]) -> LlmResult[OutputT]:
        if call.task is not LlmTask.PLAN:
            return await self._inner.generate(call, output)
        self.plans += 1
        answer = fitted(self._storyboard, output, call)
        return LlmResult(
            output=output.model_validate_json(answer.model_dump_json(by_alias=True)),
            usage=PINNED_USAGE,
            attempts=1,
            fallback_used=False,
        )
