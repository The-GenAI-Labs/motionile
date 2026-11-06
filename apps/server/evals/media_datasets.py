from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from evals.datasets import DATASETS_ROOT, DatasetFile, DatasetModel, IdentifiedCase, ensure_unique_ids, parse_file, pick
from evals.media_fixtures import FixtureName
from motionile.engine.ai.formats.spec import FORMAT_SLUGS
from motionile.engine.ai.job_options import LanguageCode
from motionile.engine.ai.storyboard_v3 import MediaRequest
from motionile.engine.media.policy import MediaOption
from motionile.engine.media.resolve import FallbackCode
from motionile.engine.media.types import LikenessReason

MEDIA_FILE: Final = "media.yaml"
MAX_FIXTURES: Final = 4

type Outcome = Literal["generated", "stock", "fallback"]
type Narration = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


class MediaScriptedHints(DatasetModel):
    query_leaks_brand: bool = False


class MediaExpectation(DatasetModel):
    outcome: Outcome
    fallback: FallbackCode | None = None
    likeness: Literal["allow", "refuse"] = "allow"
    likeness_reasons: Annotated[list[LikenessReason], Field(max_length=5)] = Field(default_factory=list[LikenessReason])
    needs_people: bool = False

    @model_validator(mode="after")
    def fallback_matches_the_outcome(self) -> Self:
        if (self.outcome == "fallback") != (self.fallback is not None):
            raise ValueError("a fallback outcome names its code and only a fallback outcome does")
        if self.likeness == "refuse" and self.fallback is not FallbackCode.LIKENESS_REFUSED:
            raise ValueError("a refused likeness ends as the likeness_refused fallback")
        if bool(self.likeness_reasons) and self.likeness != "refuse":
            raise ValueError("only a refused likeness lists reasons")
        return self


class MediaCase(IdentifiedCase):
    video_type: Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
    language: LanguageCode = "en"
    option: MediaOption = "auto"
    narration: Narration | None = None
    request: MediaRequest
    generated: Annotated[list[FixtureName], Field(max_length=MAX_FIXTURES)] = Field(default_factory=list[FixtureName])
    stock: Annotated[list[FixtureName], Field(max_length=MAX_FIXTURES)] = Field(default_factory=list[FixtureName])
    expected: MediaExpectation
    scripted: MediaScriptedHints = Field(default_factory=MediaScriptedHints)

    @model_validator(mode="after")
    def video_type_is_known(self) -> Self:
        if self.video_type not in FORMAT_SLUGS:
            raise ValueError(f"unknown video type {self.video_type}")
        return self


class MediaFile(DatasetFile):
    cases: list[MediaCase]

    @model_validator(mode="after")
    def requests_are_distinct(self) -> Self:
        ensure_unique_ids(self.cases)
        descriptions = [case.request.description for case in self.cases]
        if len(set(descriptions)) != len(descriptions):
            raise ValueError("media request descriptions must be unique because the scripted fake finds a case by it")
        return self

    def media_cases(self, identifiers: Sequence[str] | None = None) -> list[MediaCase]:
        return pick(self.cases, identifiers, "media")


@cache
def load_media_dataset(root: Path = DATASETS_ROOT) -> MediaFile:
    return parse_file(root / MEDIA_FILE, MediaFile)
