from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Annotated, Final, Self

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
)
from motionile.engine.ai.formats.fields import FormatFields, kind_issues
from motionile.engine.ai.formats.spec import FORMAT_SLUGS, FormatSpec
from motionile.engine.ai.job_options import LanguageCode
from motionile.engine.ai.skills.loader import shipped_format_specs

FORMATS_FILE: Final = "formats.yaml"

type VideoType = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]


class FormatScriptedHints(DatasetModel):
    invents_claim: bool = False


class FormatCase(IdentifiedCase):
    video_type: VideoType
    query: Query
    duration_seconds: Annotated[int, Field(ge=10, le=120)]
    aspects: Aspects
    language: LanguageCode = "en"
    format_fields: FormatFields | None = None
    scripted: FormatScriptedHints = Field(default_factory=FormatScriptedHints)

    @model_validator(mode="after")
    def fits_the_video_type(self) -> Self:
        if self.video_type not in FORMAT_SLUGS:
            raise ValueError(f"unknown video type {self.video_type}")
        spec = self.spec
        if not spec.allows_duration(self.duration_seconds):
            raise ValueError(f"{self.video_type} does not allow {self.duration_seconds} seconds")
        problems = kind_issues(spec, self.format_fields)
        if problems:
            raise ValueError(problems[0].message)
        return self

    @property
    def spec(self) -> FormatSpec:
        return shipped_format_specs()[self.video_type]

    @property
    def duration_ms(self) -> int:
        return self.duration_seconds * 1000


class FormatsFile(DatasetFile):
    cases: list[FormatCase]

    @model_validator(mode="after")
    def every_type_is_covered(self) -> Self:
        ensure_unique_ids(self.cases)
        queries = [case.query for case in self.cases]
        if len(set(queries)) != len(queries):
            raise ValueError("queries must be unique because the scripted fake finds a case by its query")
        missing = sorted(set(FORMAT_SLUGS) - {case.video_type for case in self.cases})
        if missing:
            raise ValueError(f"every video type needs a case: {', '.join(missing)}")
        return self

    def format_cases(self, identifiers: Sequence[str] | None = None) -> list[FormatCase]:
        return pick(self.cases, identifiers, "formats")


@cache
def load_formats_dataset(root: Path = DATASETS_ROOT) -> FormatsFile:
    return parse_file(root / FORMATS_FILE, FormatsFile)
