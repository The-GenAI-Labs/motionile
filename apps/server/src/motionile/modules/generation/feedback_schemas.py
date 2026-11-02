from enum import StrEnum
from typing import Annotated

from pydantic import Field, StringConstraints, field_validator

from motionile.core.schemas import StrictModel

MAX_COMMENT_CHARS = 1_000
MAX_TAGS = 8

type Comment = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_COMMENT_CHARS)]


class FeedbackTag(StrEnum):
    ACCURATE = "accurate"
    CLEAR = "clear"
    ENGAGING = "engaging"
    WELL_PACED = "well_paced"
    GOOD_VISUALS = "good_visuals"
    GOOD_VOICE = "good_voice"
    INACCURATE = "inaccurate"
    CONFUSING = "confusing"
    TOO_FAST = "too_fast"
    TOO_SLOW = "too_slow"
    WEAK_VISUALS = "weak_visuals"
    BAD_VOICE = "bad_voice"
    OFF_TOPIC = "off_topic"
    SYNC_ISSUES = "sync_issues"


class FeedbackRequest(StrictModel):
    rating: Annotated[int, Field(ge=1, le=5, strict=True)]
    tags: Annotated[list[FeedbackTag], Field(max_length=MAX_TAGS)] = Field(default_factory=list[FeedbackTag])
    comment: Comment | None = None

    @field_validator("tags")
    @classmethod
    def tags_are_unique(cls, value: list[FeedbackTag]) -> list[FeedbackTag]:
        if len(set(value)) != len(value):
            raise ValueError("tags must be unique")
        return value

    @field_validator("comment")
    @classmethod
    def blank_comment_is_none(cls, value: str | None) -> str | None:
        return value or None
