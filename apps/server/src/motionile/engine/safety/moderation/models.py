import math
from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field, field_validator

from motionile.engine.safety.types import MODERATION_CATEGORIES, ModerationScores

MAX_RESULTS: Final = 64
KNOWN_CATEGORIES: Final = frozenset(MODERATION_CATEGORIES)


class WireModel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class ModerationResult(WireModel):
    flagged: bool
    categories: dict[str, bool | None] = Field(default_factory=dict[str, bool | None])
    category_scores: dict[str, float]
    category_applied_input_types: dict[str, list[str]] = Field(default_factory=dict[str, list[str]])

    @field_validator("category_scores")
    @classmethod
    def scores_are_probabilities(cls, value: dict[str, float]) -> dict[str, float]:
        for score in value.values():
            if not math.isfinite(score) or not 0.0 <= score <= 1.0:
                raise ValueError("category scores are probabilities")
        return value

    def scores(self, model: str, request_id: str | None) -> ModerationScores:
        return ModerationScores(
            flagged=self.flagged,
            scores={
                category: score for category, score in self.category_scores.items() if category in KNOWN_CATEGORIES
            },
            applied_types={
                category: tuple(types)
                for category, types in self.category_applied_input_types.items()
                if category in KNOWN_CATEGORIES
            },
            model=model,
            request_id=request_id,
        )


class ModerationResponse(WireModel):
    id: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    model: Annotated[str, Field(min_length=1, max_length=100)]
    results: Annotated[list[ModerationResult], Field(min_length=1, max_length=MAX_RESULTS)]

    def all_scores(self) -> list[ModerationScores]:
        return [result.scores(self.model, self.id) for result in self.results]
