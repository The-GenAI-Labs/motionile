from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Final

from pydantic import Field

from motionile.engine.ai.base import AiModel

ARTICLE_KEY: Final = "article.generate"
ARTICLE_STAGE: Final = "article_generate"
ARTICLE_GUARD_STAGE: Final = "article_guard"
MAX_TITLE_CHARS: Final = 300
MAX_EXCERPT_CHARS: Final = 600
EXCERPT_CAP: Final = 300
MAX_INTRO_CHARS: Final = 2_000
MAX_HEADING_CHARS: Final = 120
MAX_SECTION_CHARS: Final = 3_000
MAX_TAKEAWAY_CHARS: Final = 300
MAX_TAKEAWAYS: Final = 6
MAX_SECTIONS: Final = 12
MAX_TAGS_INPUT: Final = 20
MAX_MARKDOWN_BYTES: Final = 90_000
MAX_CODE_LANGUAGE_CHARS: Final = 20
MAX_CODE_CHARS: Final = 4_000
DEFAULT_CODE_LANGUAGE: Final = "text"


class ArticleAdjustment(StrEnum):
    TITLE_TRIMMED = "title_trimmed"
    EXCERPT_TRIMMED = "excerpt_trimmed"
    TAGS_CLEANED = "tags_cleaned"
    TAGS_TRIMMED = "tags_trimmed"
    SECTIONS_FILLED = "sections_filled"
    SECTIONS_DROPPED = "sections_dropped"
    SOURCE_TEXT_REMOVED = "source_text_removed"
    CLAIMS_REMOVED = "claims_removed"
    MARKUP_REMOVED = "markup_removed"
    TAKEAWAYS_FILLED = "takeaways_filled"
    BANNED_WORDS_REMOVED = "banned_words_removed"
    REGENERATED = "regenerated"


class ArticleIssueCode(StrEnum):
    TITLE_TOO_LONG = "title_too_long"
    MISSING_TITLE = "missing_title"
    EXCERPT_TOO_LONG = "excerpt_too_long"
    UNSUPPORTED_NUMBER = "unsupported_number"
    SOURCE_OVERLAP = "source_overlap"
    UNKNOWN_SCENE = "unknown_scene"
    BANNED_WORD = "banned_word"


class ArticleSectionOutput(AiModel):
    scene_id: Annotated[str, Field(min_length=1, max_length=40)]
    heading: Annotated[str, Field(min_length=1, max_length=MAX_HEADING_CHARS)]
    body: Annotated[str, Field(min_length=1, max_length=MAX_SECTION_CHARS)]
    code_language: Annotated[str, Field(max_length=MAX_CODE_LANGUAGE_CHARS)] | None = None
    code: Annotated[str, Field(max_length=MAX_CODE_CHARS)] | None = None


class ArticleOutput(AiModel):
    title: Annotated[str, Field(min_length=1, max_length=MAX_TITLE_CHARS)]
    excerpt: Annotated[str, Field(min_length=1, max_length=MAX_EXCERPT_CHARS)]
    intro: Annotated[str, Field(min_length=1, max_length=MAX_INTRO_CHARS)]
    sections: Annotated[list[ArticleSectionOutput], Field(max_length=MAX_SECTIONS)] = Field(
        default_factory=list[ArticleSectionOutput]
    )
    takeaways: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=MAX_TAKEAWAY_CHARS)]], Field(max_length=10)
    ] = Field(default_factory=list[str])
    tags: Annotated[list[Annotated[str, Field(min_length=1, max_length=80)]], Field(max_length=MAX_TAGS_INPUT)] = Field(
        default_factory=list[str]
    )


class ArticleDraft(AiModel):
    platform: str
    title: str
    summary: str
    tags: list[str]
    markdown: str
    html: str
    word_count: int
    adjustments: list[ArticleAdjustment]


@dataclass(frozen=True, slots=True)
class ArticleIssue:
    code: ArticleIssueCode
    detail: str = ""

    def line(self) -> str:
        return f"{self.code.value}: {self.detail}" if self.detail else self.code.value
