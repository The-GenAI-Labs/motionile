from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Final

from pydantic import Field

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.fitting import TextCounter

CAPTION_KEY: Final = "captions.generate"
CAPTION_STAGE: Final = "caption_generate"
CAPTION_GUARD_STAGE: Final = "caption_guard"
MAX_TITLE_CHARS: Final = 300
MAX_CAPTION_CHARS: Final = 6_000
MAX_HASHTAG_INPUT: Final = 40
MAX_CHAPTER_TITLE_CHARS: Final = 60
MAX_CHAPTERS: Final = 12
DEFAULT_HASHTAG_CAP: Final = 30


class Adjustment(StrEnum):
    HASHTAGS_CLEANED = "hashtags_cleaned"
    HASHTAGS_TRIMMED = "hashtags_trimmed"
    TITLE_TRIMMED = "title_trimmed"
    CAPTION_TRIMMED = "caption_trimmed"
    CLAIMS_REMOVED = "claims_removed"
    LINKS_REMOVED = "links_removed"
    CAPTION_REPLACED = "caption_replaced"
    CHAPTERS_ADDED = "chapters_added"
    CHAPTERS_OMITTED = "chapters_omitted"
    BANNED_WORDS_REMOVED = "banned_words_removed"
    REGENERATED = "regenerated"


class IssueCode(StrEnum):
    TITLE_TOO_LONG = "title_too_long"
    CAPTION_TOO_LONG = "caption_too_long"
    UNSUPPORTED_NUMBER = "unsupported_number"
    MISSING_TITLE = "missing_title"
    BANNED_WORD = "banned_word"


class CaptionChapter(AiModel):
    scene_id: Annotated[str, Field(min_length=1, max_length=40)]
    title: Annotated[str, Field(min_length=1, max_length=MAX_CHAPTER_TITLE_CHARS * 2)]


class CaptionOutput(AiModel):
    title: Annotated[str, Field(max_length=MAX_TITLE_CHARS)] | None = None
    caption: Annotated[str, Field(min_length=1, max_length=MAX_CAPTION_CHARS)]
    hashtags: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=80)]], Field(max_length=MAX_HASHTAG_INPUT)
    ] = Field(default_factory=list[str])
    chapters: Annotated[list[CaptionChapter], Field(max_length=MAX_CHAPTERS)] = Field(
        default_factory=list[CaptionChapter]
    )


class CaptionDraft(AiModel):
    platform: str
    title: str | None
    caption: str
    hashtags: list[str]
    text: str
    length: int
    limit: int
    adjustments: list[Adjustment]


@dataclass(frozen=True, slots=True)
class CaptionLimits:
    platform: str
    caption_max: int
    count: TextCounter = field(repr=False)
    counting: str = "characters"
    title_max: int | None = None
    hashtag_max: int | None = None

    @property
    def hashtag_cap(self) -> int:
        return DEFAULT_HASHTAG_CAP if self.hashtag_max is None else self.hashtag_max

    @property
    def wants_title(self) -> bool:
        return self.title_max is not None


@dataclass(frozen=True, slots=True)
class CaptionIssue:
    code: IssueCode
    detail: str = ""

    def line(self) -> str:
        return f"{self.code.value}: {self.detail}" if self.detail else self.code.value
