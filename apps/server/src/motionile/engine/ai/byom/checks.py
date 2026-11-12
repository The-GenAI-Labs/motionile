from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from pydantic import ValidationError

from motionile.engine.ai.scenes.models import ComposableModule
from motionile.engine.ai.scenes.static_checks import check_scene_module
from motionile.engine.ai.storyboard import (
    SOURCES_SCENE_ID,
    Storyboard,
    StoryboardIssue,
    StoryboardLimits,
)

MS_PER_SECOND: Final = 1_000
STORYBOARD_PATH: Final = "storyboard"
SCENES_PATH: Final = "scenes"
MAX_SCHEMA_PROBLEMS: Final = 50
RESERVED_SCENE_ID: Final = "reserved_scene_id"
MODULE_MISSING: Final = "module_missing"
MODULE_UNEXPECTED: Final = "module_unexpected"
MODULE_DUPLICATE: Final = "module_duplicate"
TOTAL_RATE_LOW: Final = "total_speaking_rate_low"
TOTAL_RATE_HIGH: Final = "total_speaking_rate_high"
SCHEMA_INVALID: Final = "schema_invalid"


@dataclass(frozen=True, slots=True)
class SubmissionProblem:
    path: str
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class SceneEstimate:
    scene_id: str
    words: int
    target_ms: int
    estimated_ms: int

    @property
    def words_per_second(self) -> float:
        return round(self.words / (self.target_ms / MS_PER_SECOND), 3)


def scene_path(storyboard: Storyboard, scene_id: str | None) -> str:
    position = next((scene.position for scene in storyboard.scenes if scene.id == scene_id), None)
    return STORYBOARD_PATH if position is None else f"{STORYBOARD_PATH}.scenes.{position}"


def scene_estimates(storyboard: Storyboard, limits: StoryboardLimits) -> list[SceneEstimate]:
    return [
        SceneEstimate(
            scene_id=scene.id,
            words=scene.word_count,
            target_ms=scene.target_duration_ms,
            estimated_ms=limits.spoken_duration_ms(scene.narration),
        )
        for scene in storyboard.scenes
    ]


def estimated_total_ms(estimates: Sequence[SceneEstimate]) -> int:
    return sum(estimate.estimated_ms for estimate in estimates)


def storyboard_problems(storyboard: Storyboard, issues: Sequence[StoryboardIssue]) -> list[SubmissionProblem]:
    return [
        SubmissionProblem(path=scene_path(storyboard, issue.scene_id), code=issue.code.value, message=issue.message)
        for issue in issues
    ]


def reserved_scene_problems(storyboard: Storyboard) -> list[SubmissionProblem]:
    return [
        SubmissionProblem(
            path=scene_path(storyboard, scene.id),
            code=RESERVED_SCENE_ID,
            message=f"The scene ID {SOURCES_SCENE_ID!r} is reserved for the sources card. Use another ID.",
        )
        for scene in storyboard.scenes
        if scene.is_sources_card
    ]


def total_rate_warnings(storyboard: Storyboard, limits: StoryboardLimits) -> list[SubmissionProblem]:
    planned = storyboard.planned_scenes
    seconds = storyboard.planned_total_ms / MS_PER_SECOND
    if not planned or seconds <= 0:
        return []
    rate = sum(scene.word_count for scene in planned) / seconds
    if limits.min_words_per_second <= rate <= limits.max_words_per_second:
        return []
    code = TOTAL_RATE_LOW if rate < limits.min_words_per_second else TOTAL_RATE_HIGH
    return [
        SubmissionProblem(
            path=STORYBOARD_PATH,
            code=code,
            message=(
                f"The whole narration runs at {rate:.2f} words per second; aim for "
                f"{limits.min_words_per_second:.1f} to {limits.max_words_per_second:.1f}"
            ),
        )
    ]


def coverage_problems(storyboard: Storyboard, modules: Sequence[ComposableModule]) -> list[SubmissionProblem]:
    expected = [scene.id for scene in storyboard.scenes]
    counts = Counter(module.scene_id for module in modules)
    problems = [
        SubmissionProblem(
            path=scene_path(storyboard, scene_id),
            code=MODULE_MISSING,
            message=f"Scene {scene_id} has no scene module.",
        )
        for scene_id in expected
        if counts[scene_id] == 0
    ]
    for index, module in enumerate(modules):
        if module.scene_id not in expected:
            problems.append(
                SubmissionProblem(
                    path=f"{SCENES_PATH}.{index}",
                    code=MODULE_UNEXPECTED,
                    message=f"The module for {module.scene_id} matches no storyboard scene.",
                )
            )
    problems.extend(
        SubmissionProblem(
            path=SCENES_PATH,
            code=MODULE_DUPLICATE,
            message=f"Scene {scene_id} has {count} modules; send exactly one.",
        )
        for scene_id, count in sorted(counts.items())
        if count > 1
    )
    return problems


def module_problems(modules: Sequence[ComposableModule]) -> list[SubmissionProblem]:
    return [
        SubmissionProblem(path=f"{SCENES_PATH}.{index}", code=finding.code.value, message=finding.message)
        for index, module in enumerate(modules)
        for finding in check_scene_module(module)
    ]


def schema_problems(error: ValidationError, root: str = STORYBOARD_PATH) -> list[SubmissionProblem]:
    problems: list[SubmissionProblem] = []
    for detail in error.errors(include_url=False, include_input=False)[:MAX_SCHEMA_PROBLEMS]:
        location = ".".join(str(part) for part in detail["loc"])
        problems.append(
            SubmissionProblem(
                path=f"{root}.{location}" if location else root,
                code=SCHEMA_INVALID,
                message=detail["msg"],
            )
        )
    return problems
