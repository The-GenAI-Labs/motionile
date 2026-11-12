from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from evals.datasets import (
    DATASETS_ROOT,
    Aspects,
    DatasetFile,
    DatasetModel,
    IdentifiedCase,
    Query,
    ensure_unique_ids,
    parse_file,
    pick,
    scene_range_for,
    unique_aspects,
)
from motionile.engine.ai.storyboard import StoryboardLimits

LIBRARIES_FILE: Final = "libraries.yaml"
MAX_ON_SCREEN: Final = 2
MAX_KEY_TERMS: Final = 4

type Need = Literal["three-d", "chart", "equation", "icon", "particles", "sketch", "pattern", "plain"]
type SceneText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
type Brief = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
type Term = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=36)]

LIBRARY_NEEDS: Final[tuple[Need, ...]] = ("three-d", "chart", "equation", "icon", "particles", "sketch", "pattern")
PLAIN_NEED: Final[Need] = "plain"


class LibraryScene(DatasetModel):
    need: Need
    goal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    narration: SceneText
    visual_brief: Brief
    on_screen_text: Annotated[list[Term], Field(min_length=1, max_length=MAX_ON_SCREEN)]
    key_terms: Annotated[list[Term], Field(max_length=MAX_KEY_TERMS)] = Field(default_factory=list[Term])

    @property
    def words(self) -> int:
        return len(self.narration.split())


class LibraryCase(IdentifiedCase):
    query: Query
    duration_seconds: Annotated[int, Field(ge=10, le=40)]
    aspects: Aspects
    scenes: Annotated[list[LibraryScene], Field(min_length=2, max_length=4)]

    @model_validator(mode="after")
    def fits_the_storyboard_limits(self) -> Self:
        unique_aspects(self.aspects)
        low, high = scene_range_for(self.duration_seconds)
        if not low <= len(self.scenes) <= high:
            raise ValueError(f"a {self.duration_seconds} s case needs {low} to {high} scenes")
        limits = StoryboardLimits()
        rate = sum(scene.words for scene in self.scenes) / self.duration_seconds
        if not limits.min_words_per_second <= rate <= limits.max_words_per_second:
            raise ValueError(f"the narration speaks {rate:.2f} words per second, outside the storyboard limits")
        return self

    @property
    def needs(self) -> tuple[Need, ...]:
        return tuple(scene.need for scene in self.scenes)


class LibrariesFile(DatasetFile):
    cases: list[LibraryCase]

    @model_validator(mode="after")
    def covers_every_need(self) -> Self:
        ensure_unique_ids(self.cases)
        queries = [case.query for case in self.cases]
        if len(set(queries)) != len(queries):
            raise ValueError("library case queries must be unique")
        covered = {need for case in self.cases for need in case.needs}
        missing = [need for need in (*LIBRARY_NEEDS, PLAIN_NEED) if need not in covered]
        if missing:
            raise ValueError(f"no case covers the needs: {', '.join(missing)}")
        return self

    def library_cases(self, identifiers: Sequence[str] | None = None) -> list[LibraryCase]:
        return pick(self.cases, identifiers, "libraries")


@cache
def load_libraries_dataset(root: Path = DATASETS_ROOT) -> LibrariesFile:
    return parse_file(root / LIBRARIES_FILE, LibrariesFile)
