import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Protocol
from uuid import UUID

from pydantic import JsonValue

from motionile.core.resources import Resources
from motionile.engine.ai.articles import ArticleDraft
from motionile.engine.ai.captions import CaptionDraft
from motionile.mcp.links import WebLinks, publication_uri
from motionile.mcp.models.publishing import (
    AccountItem,
    AccountList,
    DraftArticle,
    DraftPublicationInput,
    DraftTarget,
    PublicationDraft,
    PublicationEstimate,
    PublicationStatusView,
    PublicationTargetStatus,
    PublishPlan,
    PublishPlanTarget,
    PublishResult,
    TargetDisclosure,
    TargetIssue,
)
from motionile.mcp.ports import ReservationHook
from motionile.mcp.principal import McpPrincipal
from motionile.modules.publishing import (
    AccountNotFoundError,
    ContentKind,
    JobRef,
    Platform,
    PublicationCreateRequest,
    PublicationNotFoundError,
    PublicationStatus,
    TargetInput,
    accounts_service_for,
    article_service_for,
    caption_service_for,
    publications_service_for,
    publish_flow_for,
)

ACCOUNT_SCAN_LIMIT: Final = 100
POLL_SECONDS: Final = 15
ACTIVE_ACCOUNT: Final = "active"
DISCLOSURE_SETTING: Final = "aiDisclosure"
ARTICLE_TITLE: Final = "title"
ARTICLE_SUMMARY: Final = "summary"
ARTICLE_MARKDOWN: Final = "markdown"
ARTICLE_HTML: Final = "html"
WORDS_PATTERN: Final = re.compile(r"\S+")
TERMINAL: Final = frozenset(
    {
        PublicationStatus.COMPLETED,
        PublicationStatus.PARTIALLY_FAILED,
        PublicationStatus.FAILED,
        PublicationStatus.CANCELLED,
    }
)


def text_of(article: Mapping[str, JsonValue], name: str) -> str:
    value = article.get(name)
    return value if isinstance(value, str) else ""


def article_of(article: Mapping[str, JsonValue] | None) -> DraftArticle | None:
    if article is None:
        return None
    return DraftArticle(
        title=text_of(article, ARTICLE_TITLE),
        summary=text_of(article, ARTICLE_SUMMARY),
        markdown=text_of(article, ARTICLE_MARKDOWN),
        word_count=len(WORDS_PATTERN.findall(text_of(article, ARTICLE_MARKDOWN))),
    )


class CaptionWriter(Protocol):
    async def generate(
        self,
        job: JobRef,
        platform: Platform,
        target_settings: Mapping[str, JsonValue] | None = None,
        instructions: str | None = None,
    ) -> CaptionDraft: ...


class ArticleWriter(Protocol):
    async def generate(
        self, job: JobRef, platform: Platform, instructions: str | None = None, *, tone: str | None = None
    ) -> ArticleDraft: ...


@dataclass(frozen=True, slots=True)
class PostWriters:
    captions: CaptionWriter
    articles: ArticleWriter


async def draft_target(  # noqa: PLR0913, PLR0917
    writers: PostWriters,
    user_id: UUID,
    request: DraftPublicationInput,
    account_id: UUID,
    platform: Platform,
    disclosure: Mapping[str, JsonValue],
) -> TargetInput:
    job = JobRef(user_id, request.video_id)
    if platform.content_kind is ContentKind.ARTICLE:
        article = await writers.articles.generate(job, platform, request.instructions, tone=request.tone)
        return TargetInput(
            account_id=account_id,
            title=article.title,
            caption=article.summary,
            hashtags=article.tags,
            settings=dict(disclosure),
            article={
                ARTICLE_TITLE: article.title,
                ARTICLE_SUMMARY: article.summary,
                ARTICLE_MARKDOWN: article.markdown,
                ARTICLE_HTML: article.html,
            },
        )
    settings = {"tone": request.tone} if request.tone else None
    draft = await writers.captions.generate(job, platform, settings, request.instructions)
    return TargetInput(
        account_id=account_id,
        title=draft.title,
        caption=draft.caption,
        hashtags=draft.hashtags,
        settings=dict(disclosure),
    )


class PublishingAdapter:
    def __init__(self, resources: Resources, links: WebLinks) -> None:
        self._resources = resources
        self._links = links

    async def accounts(self, user_id: UUID, cursor: str | None, limit: int) -> AccountList:
        codec = self._resources.cursor_codec
        listing = await accounts_service_for(self._resources).list_accounts(
            user_id, codec.decode(cursor) if cursor else None, limit, include_disconnected=False
        )
        return AccountList(
            accounts=[
                AccountItem(
                    id=str(item.id),
                    platform=item.platform.value,
                    display_name=item.display_name,
                    handle=item.handle,
                    status=item.status.value,
                    usable=item.status.value == ACTIVE_ACCOUNT,
                )
                for item in listing.items
            ],
            next_cursor=codec.encode(listing.next_cursor) if listing.next_cursor is not None else None,
            connect_url=self._links.accounts,
        )

    async def draft(self, principal: McpPrincipal, request: DraftPublicationInput) -> PublicationDraft:
        user_id = principal.user_id
        listing = await accounts_service_for(self._resources).list_accounts(
            user_id, None, ACCOUNT_SCAN_LIMIT, include_disconnected=False
        )
        platforms = {item.id: item.platform for item in listing.items}
        missing = [account for account in request.account_ids if account not in platforms]
        if missing:
            raise AccountNotFoundError
        disclosure: dict[str, JsonValue] = (
            {DISCLOSURE_SETTING: request.ai_disclosure} if request.ai_disclosure is not None else {}
        )
        writers = PostWriters(caption_service_for(self._resources), article_service_for(self._resources))
        targets = [
            await draft_target(writers, user_id, request, account_id, platforms[account_id], disclosure)
            for account_id in request.account_ids
        ]
        service = publications_service_for(self._resources)
        created = await service.create(
            user_id,
            PublicationCreateRequest(
                job_id=request.video_id,
                scheduled_at=request.scheduled_at,
                timezone=request.timezone,
                targets=targets,
            ),
        )
        report = await service.validate(user_id, created.id)
        estimate = await service.estimate(user_id, created.id)
        issues = {item.target_id: item for item in report.targets}
        return PublicationDraft(
            publication_id=str(created.id),
            video_id=str(created.job_id),
            status=created.status.value,
            scheduled_at=created.scheduled_at.isoformat() if created.scheduled_at else None,
            valid=report.valid,
            targets=[
                DraftTarget(
                    target_id=str(target.id),
                    account_id=str(target.account_id),
                    platform=target.platform.value,
                    aspect=target.aspect.value,
                    title=target.title,
                    caption=target.caption,
                    hashtags=list(target.hashtags),
                    article=article_of(target.article),
                    disclosure=TargetDisclosure(
                        required=target.disclosure.required,
                        applied=target.disclosure.applied,
                        method=target.disclosure.method.value if target.disclosure.method is not None else None,
                        field=target.disclosure.field,
                        locked=target.disclosure.locked,
                    ),
                    valid=issues[target.id].valid if target.id in issues else True,
                    issues=[
                        TargetIssue(code=issue.code, message=issue.message, severity=issue.severity)
                        for issue in (issues[target.id].issues if target.id in issues else [])
                    ],
                )
                for target in created.targets
            ],
            estimate=PublicationEstimate(
                total_credits=estimate.held_credits,
                available_credits=estimate.available_credits,
                affordable=estimate.affordable,
            ),
            composer_url=self._links.composer(created.job_id, created.id),
            resource_uri=publication_uri(created.id),
        )

    async def plan(self, user_id: UUID, publication_id: UUID) -> PublishPlan:
        service = publications_service_for(self._resources)
        view = await service.get(user_id, publication_id)
        estimate = await service.estimate(user_id, publication_id)
        valid = (
            (await service.validate(user_id, publication_id)).valid if view.status is PublicationStatus.DRAFT else False
        )
        return PublishPlan(
            publication_id=str(view.id),
            status=view.status.value,
            scheduled_at=view.scheduled_at.isoformat() if view.scheduled_at else None,
            timezone=view.timezone,
            targets=[
                PublishPlanTarget(
                    platform=target.platform.value,
                    account=(target.account.display_name or target.account.handle or str(target.account_id))
                    if target.account is not None
                    else str(target.account_id),
                    title=target.title,
                    caption=target.caption,
                    ai_label=target.disclosure.applied,
                )
                for target in view.targets
            ],
            credits=estimate.held_credits,
            valid=valid,
        )

    async def publish(
        self, principal: McpPrincipal, publication_id: UUID, *, max_credits: int, on_reserved: ReservationHook
    ) -> PublishResult:
        view = await publish_flow_for(self._resources).publish(
            principal.user_id, publication_id, None, max_credits=max_credits, on_reserved=on_reserved
        )
        scheduled = view.status is PublicationStatus.SCHEDULED
        return PublishResult(
            publication_id=str(view.id),
            outcome="scheduled" if scheduled else "publishing",
            status=view.status.value,
            scheduled_at=view.scheduled_at.isoformat() if view.scheduled_at else None,
            credits_reserved=view.summary.credits_reserved,
            poll_after_seconds=None if scheduled else POLL_SECONDS,
            web_url=self._links.publication(view.id),
            resource_uri=publication_uri(view.id),
        )

    async def get(self, user_id: UUID, publication_id: UUID) -> PublicationStatusView:
        view = await publications_service_for(self._resources).get(user_id, publication_id)
        terminal = view.status in TERMINAL
        return PublicationStatusView(
            publication_id=str(view.id),
            video_id=str(view.job_id),
            status=view.status.value,
            scheduled_at=view.scheduled_at.isoformat() if view.scheduled_at else None,
            targets=[
                PublicationTargetStatus(
                    target_id=str(target.id),
                    platform=target.platform.value,
                    status=target.status.value,
                    post_url=target.external_url,
                    error=target.last_error,
                )
                for target in view.targets
            ],
            credits_reserved=view.summary.credits_reserved,
            credits_charged=view.summary.credits_charged,
            terminal=terminal,
            poll_after_seconds=None if terminal else POLL_SECONDS,
            web_url=self._links.publication(view.id),
            resource_uri=publication_uri(view.id),
        )

    async def owns(self, user_id: UUID, publication_id: UUID) -> bool:
        try:
            await publications_service_for(self._resources).get(user_id, publication_id)
        except PublicationNotFoundError:
            return False
        return True
