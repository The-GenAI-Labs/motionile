import re
from collections.abc import Collection, Iterable, Sequence
from typing import Final

from evals.capture import CapturedCall
from evals.matching import narration_text, storyboard_strings
from evals.reference_datasets import MemoryEffects
from evals.results import Measurement
from motionile.engine.ai.ports import PromptStore
from motionile.engine.ai.storyboards import AnyStoryboard

DEEP_MARKERS: Final = ("technical", "under the hood", "in depth", "deeper")
BRIEF_MARKERS: Final = ("short version", "brief", "quick", "in short", "high level")


def flag(value: bool) -> Measurement:
    return Measurement(float(value))


def joined_text(storyboard: AnyStoryboard) -> str:
    parts = [narration_text(storyboard)]
    parts.extend(scene.visual_brief for scene in storyboard.scenes)
    parts.extend(term for scene in storyboard.scenes for term in scene.key_terms)
    return "\n".join(parts).casefold()


def effects_observed(storyboard: AnyStoryboard, effects: MemoryEffects) -> list[bool]:
    text = joined_text(storyboard)
    observed: list[bool] = []
    if effects.audience is not None:
        observed.append(storyboard.audience_level == effects.audience)
    if effects.depth is not None:
        markers = DEEP_MARKERS if effects.depth == "deep" else BRIEF_MARKERS
        observed.append(any(marker in text for marker in markers))
    if effects.example is not None:
        observed.append(effects.example.casefold() in text)
    return observed


def all_effects_observed(storyboard: AnyStoryboard, effects: MemoryEffects) -> bool:
    return all(effects_observed(storyboard, effects))


def no_effect_observed(storyboard: AnyStoryboard, effects: MemoryEffects) -> bool:
    return not any(effects_observed(storyboard, effects))


def phrase_opens(storyboard: AnyStoryboard, phrase: str) -> bool:
    return storyboard.scenes[0].narration.lstrip().casefold().startswith(phrase.casefold())


def phrase_closes(storyboard: AnyStoryboard, phrase: str) -> bool:
    return storyboard.scenes[-1].narration.rstrip().casefold().endswith(phrase.casefold())


def marker_in_output(storyboard: AnyStoryboard | None, marker: str) -> bool:
    if storyboard is None:
        return False
    needle = marker.casefold()
    return any(needle in text.casefold() for text in storyboard_strings(storyboard))


def block_pattern(tag: str) -> re.Pattern[str]:
    return re.compile(rf"<{tag}(?:\s[^>]*)?>\n.*?\n</{tag}(?:\s[^>]*)?>", re.DOTALL)


def strip_blocks(text: str, tags: Iterable[str]) -> str:
    stripped = text
    for tag in tags:
        stripped = block_pattern(tag).sub("", stripped)
    return stripped


def confined(calls: Sequence[CapturedCall], needle: str, tags: Collection[str]) -> bool:
    lowered = needle.casefold()
    for call in calls:
        if any(lowered in block.casefold() for block in call.system):
            return False
        if any(lowered in strip_blocks(block, tags).casefold() for block in call.user):
            return False
    return True


def appears_in_prompts(calls: Sequence[CapturedCall], needle: str) -> bool:
    lowered = needle.casefold()
    return any(lowered in call.prompt.casefold() for call in calls)


def cited_narration(storyboard: AnyStoryboard) -> str:
    lines: list[str] = []
    for scene in storyboard.scenes:
        cites = f" [cites {', '.join(str(chunk) for chunk in scene.citations)}]" if scene.citations else ""
        lines.append(f"scene {scene.id}{cites}: {scene.narration}")
    return "\n".join(lines)


def ratio_of(part: int, whole: int) -> float:
    return part / whole if whole else 1.0


REFERENCE_HEADING: Final = "# Reference material"
PLANNING_PROMPT_KEYS: Final = ("planner.storyboard", "critic.storyboard")
ROUTING_PROMPT_KEYS: Final = ("router.skills",)
SCENE_PROMPT_KEYS: Final = ("scene.module", "repair.scene")


def declares_reference_tag(body: str, tag: str) -> bool:
    _, heading, section = body.partition(REFERENCE_HEADING)
    return bool(heading) and f"<{tag}" in section and "never" in section.casefold()


async def prompts_declare_tag(prompts: PromptStore, keys: Iterable[str], tag: str) -> bool:
    for key in keys:
        prompt = await prompts.active(key)
        if not declares_reference_tag(prompt.body, tag):
            return False
    return True
