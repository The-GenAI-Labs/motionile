from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import UUID

from pydantic import JsonValue

from motionile.engine.ai.articles import ArticleDraft
from motionile.engine.ai.captions import CaptionDraft
from motionile.mcp.backend.publishing import PostWriters, article_of, draft_target
from motionile.mcp.models.publishing import DraftPublicationInput
from motionile.modules.publishing import JobRef, Platform

USER = UUID(int=1)
VIDEO = UUID(int=2)
ACCOUNT = UUID(int=3)


@dataclass
class Captions:
    calls: list[tuple[Platform, Mapping[str, JsonValue] | None, str | None]] = field(
        default_factory=list[tuple[Platform, Mapping[str, JsonValue] | None, str | None]]
    )

    async def generate(
        self,
        job: JobRef,
        platform: Platform,
        target_settings: Mapping[str, JsonValue] | None = None,
        instructions: str | None = None,
    ) -> CaptionDraft:
        assert job == JobRef(USER, VIDEO)
        self.calls.append((platform, target_settings, instructions))
        return CaptionDraft(
            platform=platform.value,
            title="TCP in a minute",
            caption="How TCP keeps order",
            hashtags=["tcp"],
            text="How TCP keeps order #tcp",
            length=24,
            limit=2200,
            adjustments=[],
        )


@dataclass
class Articles:
    calls: list[tuple[Platform, str | None, str | None]] = field(
        default_factory=list[tuple[Platform, str | None, str | None]]
    )

    async def generate(
        self, job: JobRef, platform: Platform, instructions: str | None = None, *, tone: str | None = None
    ) -> ArticleDraft:
        assert job == JobRef(USER, VIDEO)
        self.calls.append((platform, instructions, tone))
        return ArticleDraft(
            platform=platform.value,
            title="How TCP keeps order",
            summary="Sequence numbers and acknowledgements, explained.",
            tags=["networking", "tcp"],
            markdown="# How TCP keeps order\n\nSequence numbers count every byte.",
            html="<h1>How TCP keeps order</h1><p>Sequence numbers count every byte.</p>",
            word_count=9,
            adjustments=[],
        )


def request() -> DraftPublicationInput:
    return DraftPublicationInput.model_validate(
        {"videoId": str(VIDEO), "accountIds": [str(ACCOUNT)], "tone": "friendly", "instructions": "mention ports"}
    )


async def test_a_blog_target_gets_a_generated_article_through_the_article_engine() -> None:
    captions, articles = Captions(), Articles()

    target = await draft_target(
        PostWriters(captions, articles), USER, request(), ACCOUNT, Platform.DEVTO, {"aiDisclosure": True}
    )

    assert articles.calls == [(Platform.DEVTO, "mention ports", "friendly")]
    assert captions.calls == []
    assert target.title == "How TCP keeps order"
    assert target.caption == "Sequence numbers and acknowledgements, explained."
    assert target.hashtags == ["networking", "tcp"]
    assert target.settings == {"aiDisclosure": True}
    assert target.article is not None
    assert target.article["markdown"] == "# How TCP keeps order\n\nSequence numbers count every byte."
    assert target.article["html"] == "<h2>How TCP keeps order</h2><p>Sequence numbers count every byte.</p>"


async def test_a_video_target_keeps_the_caption_engine() -> None:
    captions, articles = Captions(), Articles()

    target = await draft_target(PostWriters(captions, articles), USER, request(), ACCOUNT, Platform.YOUTUBE, {})

    assert captions.calls == [(Platform.YOUTUBE, {"tone": "friendly"}, "mention ports")]
    assert articles.calls == []
    assert target.article is None
    assert target.caption == "How TCP keeps order"


def test_the_draft_view_reports_the_article_and_its_word_count() -> None:
    view = article_of({"title": "T", "summary": "S", "markdown": "one two three", "html": "<p>one two three</p>"})

    assert view is not None
    assert (view.title, view.summary, view.word_count) == ("T", "S", 3)
    assert article_of(None) is None
