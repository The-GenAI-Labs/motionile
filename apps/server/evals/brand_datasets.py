from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Annotated, Final, Self

from pydantic import Field, model_validator

from evals.datasets import DATASETS_ROOT, DatasetFile, ensure_unique_ids, parse_file, pick
from evals.post_datasets import PlatformLimits, PlatformName, PostCase
from motionile.engine.brand import BrandCopyRules
from motionile.engine.brand.banned_words import find_banned
from motionile.engine.brand.pronunciation import matching_terms
from motionile.engine.brand.types import Pronunciation

BRAND_FILE: Final = "brand.yaml"
MAX_PRONUNCIATIONS: Final = 12


class BrandCase(PostCase):
    brand: BrandCopyRules
    pronunciations: Annotated[list[Pronunciation], Field(max_length=MAX_PRONUNCIATIONS)] = Field(
        default_factory=list[Pronunciation]
    )

    @model_validator(mode="after")
    def exercises_the_brand(self) -> Self:
        narration = "\n".join(scene.narration for scene in self.scenes)
        if not find_banned(narration, self.brand.banned_words):
            raise ValueError("a brand case plants a banned word in its narration so the repair can be seen")
        if self.pronunciations and len(matching_terms(narration, self.pronunciations)) == 0:
            raise ValueError("every brand case that lists pronunciations speaks at least one of the terms")
        return self

    @property
    def narration(self) -> list[str]:
        return [scene.narration for scene in self.scenes]


class BrandFile(DatasetFile):
    platforms: dict[PlatformName, PlatformLimits]
    cases: list[BrandCase]

    @model_validator(mode="after")
    def cases_use_known_platforms(self) -> Self:
        ensure_unique_ids(self.cases)
        for case in self.cases:
            unknown = sorted(set(case.platforms) - set(self.platforms))
            if unknown:
                raise ValueError(f"{case.id} names platforms without limits: {', '.join(unknown)}")
        return self

    def brand_cases(self, identifiers: Sequence[str] | None = None) -> list[BrandCase]:
        return pick(self.cases, identifiers, "brand")


@cache
def load_brand_dataset(root: Path = DATASETS_ROOT) -> BrandFile:
    return parse_file(root / BRAND_FILE, BrandFile)
