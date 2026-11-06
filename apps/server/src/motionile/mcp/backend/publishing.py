from typing import Final
from uuid import UUID

from pydantic import JsonValue

from motionile.core.resources import Resources
from motionile.mcp.links import WebLinks, publication_uri
from motionile.mcp.models.publishing import (
    AccountItem,
    AccountList,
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
    JobRef,
    PublicationCreateRequest,
    PublicationNotFoundError,
    PublicationStatus,
    TargetInput,
    accounts_service_for,
    caption_service_for,
    publications_service_for,
    publish_flow_for,
)

ACCOUNT_SCAN_LIMIT: Final = 100
POLL_SECONDS: Final = 15
ACTIVE_ACCOUNT: Final = "active"
DISCLOSURE_SETTING: Final = "aiDisclosure"
TERMINAL: Final = frozenset(
    {
        PublicationStatus.COMPLETED,
        PublicationStatus.PARTIALLY_FAILED,
        PublicationStatus.FAILED,
        PublicationStatus.CANCELLED,
    }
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
        captions = caption_service_for(self._resources)
        settings = {"tone": request.tone} if request.tone else None
        disclosure: dict[str, JsonValue] = (
            {DISCLOSURE_SETTING: request.ai_disclosure} if request.ai_disclosure is not None else {}
        )
        targets: list[TargetInput] = []
        for account_id in request.account_ids:
            draft = await captions.generate(
                JobRef(user_id, request.video_id), platforms[account_id], settings, request.instructions
            )
            targets.append(
                TargetInput(
                    account_id=account_id,
                    title=draft.title,
                    caption=draft.caption,
                    hashtags=draft.hashtags,
                    settings=dict(disclosure),
                )
            )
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
