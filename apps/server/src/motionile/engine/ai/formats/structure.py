import re
from collections.abc import Sequence
from typing import Final

from motionile.engine.ai.claims import comparable_text, sentences_of
from motionile.engine.ai.formats.fields import FormatFieldsValue, cta_text_of
from motionile.engine.ai.formats.spec import FormatSpec
from motionile.engine.ai.storyboard import (
    StoryboardDocument,
    StoryboardIssue,
    StoryboardIssueCode,
    StoryboardLimits,
    StoryboardScene,
)

BRAND_SCENE_IDS: Final = frozenset({"brand-intro", "brand-outro"})
STEP_NUMBER: Final = re.compile(
    r"^(?:(?:step|tip|no\.?)\s*#?\s*(?P<named>\d{1,2})\b|#(?P<hashed>\d{1,2})\b|(?P<plain>\d{1,2})[.):](?=\s|$))",
    re.IGNORECASE,
)
MIN_STEPS: Final = 2
MAX_FRAMING_SCENES: Final = 1
MILLISECONDS: Final = 1000


def content_scenes(storyboard: StoryboardDocument) -> list[StoryboardScene]:
    return [scene for scene in storyboard.planned_scenes if scene.id not in BRAND_SCENE_IDS]


def scene_text(scene: StoryboardScene) -> str:
    return "\n".join([scene.narration, *scene.on_screen_text])


def opening_words(scene: StoryboardScene) -> int:
    sentences = sentences_of(scene.narration)
    first = sentences[0] if sentences else scene.narration
    return len(first.split())


def hook_issues(storyboard: StoryboardDocument, spec: FormatSpec, limits: StoryboardLimits) -> list[StoryboardIssue]:
    window = spec.hook_window_ms
    scenes = content_scenes(storyboard)
    if window is None or not scenes:
        return []
    opening = scenes[0]
    words = opening_words(opening)
    spoken_ms = round(words / limits.max_words_per_second * MILLISECONDS)
    if spoken_ms > window:
        return [
            StoryboardIssue(
                code=StoryboardIssueCode.HOOK_TOO_LATE,
                scene_id=opening.id,
                message=(
                    f"The opening sentence of scene {opening.id} has {words} words and lands after about "
                    f"{spoken_ms / MILLISECONDS:.1f} s; the {spec.slug} video type needs the hook within "
                    f"{window / MILLISECONDS:.1f} s"
                ),
                detail={"words": words, "spokenMs": spoken_ms, "windowMs": window},
            )
        ]
    if not opening.on_screen_text:
        return [
            StoryboardIssue(
                code=StoryboardIssueCode.HOOK_TOO_LATE,
                scene_id=opening.id,
                message=f"Scene {opening.id} opens the {spec.slug} video without on-screen text for the hook",
                detail={"windowMs": window, "onScreenItems": 0},
            )
        ]
    return []


def cta_issues(
    storyboard: StoryboardDocument, spec: FormatSpec, fields: FormatFieldsValue | None
) -> list[StoryboardIssue]:
    cta = cta_text_of(fields)
    scenes = content_scenes(storyboard)
    if not spec.single_cta or cta is None or not scenes:
        return []
    needle = comparable_text(cta)
    hits = [scene.id for scene in scenes if needle in comparable_text(scene_text(scene))]
    if len(hits) != 1:
        return [
            StoryboardIssue(
                code=StoryboardIssueCode.CTA_COUNT,
                message=(
                    f"The call to action appears in {len(hits)} scenes; the {spec.slug} video type uses it "
                    "exactly once, in the final scene"
                ),
                detail={"found": len(hits), "expected": 1},
            )
        ]
    if hits[0] != scenes[-1].id:
        return [
            StoryboardIssue(
                code=StoryboardIssueCode.CTA_POSITION,
                scene_id=hits[0],
                message=f"The call to action is in scene {hits[0]}; it belongs in the final scene {scenes[-1].id}",
            )
        ]
    return []


def step_number(scene: StoryboardScene) -> int | None:
    if not scene.on_screen_text:
        return None
    match = STEP_NUMBER.match(scene.on_screen_text[0].strip())
    if match is None:
        return None
    return int(match["named"] or match["hashed"] or match["plain"])


def step_problem(numbers: Sequence[int | None]) -> str | None:
    positions = [index for index, number in enumerate(numbers) if number is not None]
    if len(positions) < MIN_STEPS:
        return "too_few_steps"
    first, last = positions[0], positions[-1]
    if positions != list(range(first, last + 1)):
        return "unnumbered_scene_between_steps"
    if [numbers[index] for index in positions] != list(range(1, len(positions) + 1)):
        return "steps_out_of_order"
    if first > MAX_FRAMING_SCENES or len(numbers) - 1 - last > MAX_FRAMING_SCENES:
        return "too_many_framing_scenes"
    return None


def steps_issues(storyboard: StoryboardDocument, spec: FormatSpec) -> list[StoryboardIssue]:
    if not spec.numbered_steps:
        return []
    numbers = [step_number(scene) for scene in content_scenes(storyboard)]
    problem = step_problem(numbers)
    if problem is None:
        return []
    found = sum(number is not None for number in numbers)
    return [
        StoryboardIssue(
            code=StoryboardIssueCode.STEPS_UNNUMBERED,
            message=(
                f"The {spec.slug} video type needs consecutive numbered steps (1, 2, 3, ...) as the first on-screen "
                f"item of each step scene, with at most one opening and one closing scene; found {found} "
                f"numbered scenes ({problem.replace('_', ' ')})"
            ),
            detail={"numbered": found, "minimum": MIN_STEPS, "reason": problem},
        )
    ]


def duration_preset_issues(storyboard: StoryboardDocument, spec: FormatSpec) -> list[StoryboardIssue]:
    requested = storyboard.target_duration_ms
    minimum = spec.min_duration_s * MILLISECONDS
    maximum = spec.max_duration_s * MILLISECONDS
    if minimum <= requested <= maximum:
        return []
    return [
        StoryboardIssue(
            code=StoryboardIssueCode.DURATION_PRESET,
            message=(
                f"The storyboard lasts {requested / MILLISECONDS:.0f} s; the {spec.slug} video type runs "
                f"{spec.min_duration_s} to {spec.max_duration_s} s"
            ),
            detail={"requestedMs": requested, "minimumMs": minimum, "maximumMs": maximum},
        )
    ]


def structure_issues(
    storyboard: StoryboardDocument,
    spec: FormatSpec,
    *,
    fields: FormatFieldsValue | None = None,
    limits: StoryboardLimits | None = None,
) -> list[StoryboardIssue]:
    checked = limits or StoryboardLimits()
    return [
        *duration_preset_issues(storyboard, spec),
        *hook_issues(storyboard, spec, checked),
        *cta_issues(storyboard, spec, fields),
        *steps_issues(storyboard, spec),
    ]
