from typing import Annotated, Final
from uuid import UUID

from pydantic import StringConstraints

from motionile.core.schemas import ResponseModel, StrictModel
from motionile.engine.ai.articles import ArticleAdjustment, ArticleDraft
from motionile.engine.ai.captions import Adjustment, CaptionDraft
from motionile.modules.publishing.captions_limits import MAX_INSTRUCTION_CHARS, MAX_TONE_CHARS
from motionile.modules.publishing.domain import Platform

MAX_MARKDOWN_CHARS: Final = 20_000

type Instructions = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_INSTRUCTION_CHARS)
]
type Tone = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TONE_CHARS)]
type MarkdownBody = Annotated[str, StringConstraints(min_length=1, max_length=MAX_MARKDOWN_CHARS)]


class CaptionGenerateRequest(StrictModel):
    job_id: UUID
    publication_id: UUID | None = None
    platform: Platform
    tone: Tone | None = None
    instructions: Instructions | None = None


class ArticleGenerateRequest(StrictModel):
    job_id: UUID
    publication_id: UUID | None = None
    platform: Platform
    tone: Tone | None = None
    instructions: Instructions | None = None


class ArticleRenderRequest(StrictModel):
    markdown: MarkdownBody


class CaptionDraftView(ResponseModel):
    platform: Platform
    title: str | None
    caption: str
    hashtags: list[str]
    text: str
    length: int
    limit: int
    adjustments: list[Adjustment]

    @classmethod
    def of(cls, draft: CaptionDraft) -> "CaptionDraftView":
        return cls(
            platform=Platform(draft.platform),
            title=draft.title,
            caption=draft.caption,
            hashtags=list(draft.hashtags),
            text=draft.text,
            length=draft.length,
            limit=draft.limit,
            adjustments=list(draft.adjustments),
        )


class ArticleDraftView(ResponseModel):
    platform: Platform
    title: str
    summary: str
    tags: list[str]
    markdown: str
    html: str
    word_count: int
    adjustments: list[ArticleAdjustment]

    @classmethod
    def of(cls, draft: ArticleDraft) -> "ArticleDraftView":
        return cls(
            platform=Platform(draft.platform),
            title=draft.title,
            summary=draft.summary,
            tags=list(draft.tags),
            markdown=draft.markdown,
            html=draft.html,
            word_count=draft.word_count,
            adjustments=list(draft.adjustments),
        )


class ArticleHtmlView(ResponseModel):
    html: str
