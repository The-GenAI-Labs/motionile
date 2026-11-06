from dataclasses import dataclass
from datetime import UTC, timedelta
from typing import Final, Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.pagination import Cursor, CursorCodec, build_page
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.moderation.domain import (
    DUPLICATE_WINDOW,
    MODERATOR_SOURCE,
    VELOCITY_BATCH,
    VELOCITY_REPORT_COOLDOWN,
    VELOCITY_SOURCE,
    VELOCITY_WINDOW,
    ModerationAction,
    reason_label,
)
from motionile.modules.moderation.exceptions import (
    ModeratedUserNotFoundError,
    ReportActionNotApplicableError,
    ReportAlreadyHandledError,
    ReportNotFoundError,
    ShareLinkNotFoundError,
)
from motionile.modules.moderation.models import ContentReport
from motionile.modules.moderation.ports import (
    AccountLimiter,
    AuditRecorder,
    FastCreatorQuery,
    ModerationSettings,
    NoticeSender,
    OwnerDirectory,
    ReportStoreFactory,
    ShareModeration,
)
from motionile.modules.moderation.repository import Handling, NewShareReport
from motionile.modules.moderation.schemas import (
    AccountLimitView,
    AdminReportDetail,
    AdminReportPage,
    AdminReportQuery,
    AdminReportSummary,
    ApplyLimitsRequest,
    OwnerSummaryView,
    ReportActionRequest,
    ReportCreateRequest,
    ReportReceipt,
    ShareBlockView,
    ShareSubjectView,
)
from motionile.modules.notifications import TrustTemplateName

AUTO_LIMIT_HOURS: Final = "abuse.auto_limit_hours"
AUTO_LIMIT_ENABLED: Final = "abuse.auto_limit_enabled"
VELOCITY_THRESHOLD: Final = "abuse.velocity_jobs_per_hour"
AUDIT_TARGET: Final = "content_report"
BLOCK_REASON_LIMIT: Final = 500

logger = structlog.get_logger(__name__)


class TextScreen(Protocol):
    async def screen(self, user_id: UUID | None, text: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class Reporter:
    user_id: UUID | None
    ip: str | None


@dataclass(frozen=True, slots=True)
class Moderator:
    user_id: UUID | None
    context: AuditContext


@dataclass(frozen=True, slots=True)
class ModerationDeps:
    reports: ReportStoreFactory
    shares: ShareModeration
    owners: OwnerDirectory
    limiter: AccountLimiter
    settings: ModerationSettings
    notify: NoticeSender
    audit: AuditRecorder
    clock: Clock
    screen: TextScreen


@dataclass(frozen=True, slots=True)
class Outcome:
    status: str
    action: ModerationAction | None
    resolution: str | None


@dataclass(frozen=True, slots=True)
class VelocityResult:
    flagged: int
    limited: int


def summary_of(report: ContentReport) -> AdminReportSummary:
    return AdminReportSummary.model_validate(report)


def until_text(limit_until_iso: str) -> str:
    return limit_until_iso.replace("+00:00", " UTC").replace("T", " ")


class ReportIntake:
    def __init__(self, deps: ModerationDeps) -> None:
        self._deps = deps

    async def report(self, session: AsyncSession, request: ReportCreateRequest, reporter: Reporter) -> ReportReceipt:
        if request.details:
            await self._deps.screen.screen(reporter.user_id, request.details)
        target = await self._deps.shares.report_target(session, request.share_slug)
        if target is None:
            logger.info("moderation.report_without_live_subject", reason=request.reason)
            return ReportReceipt()
        store = self._deps.reports(session)
        since = self._deps.clock.now() - DUPLICATE_WINDOW
        if await store.has_open_duplicate(target.link_id, reporter.user_id, reporter.ip, since):
            return ReportReceipt()
        report = await store.insert_share_report(
            NewShareReport(
                share_link_id=target.link_id,
                job_id=target.job_id,
                subject_user_id=target.owner_id,
                reason=request.reason,
                details=request.details,
                reporter_id=reporter.user_id,
                reporter_email=str(request.email) if request.email is not None else None,
                reporter_ip=reporter.ip,
            )
        )
        logger.info("moderation.report_received", report_id=str(report.id), reason=request.reason)
        return ReportReceipt()


class ModerationQueue:
    def __init__(self, deps: ModerationDeps) -> None:
        self._deps = deps

    async def page(
        self, session: AsyncSession, moderator: Moderator, query: AdminReportQuery, codec: CursorCodec
    ) -> AdminReportPage:
        cursor = codec.decode(query.cursor) if query.cursor else None
        rows = await self._deps.reports(session).page(query.status, query.reason, cursor, query.limit)
        items, next_cursor = build_page(
            rows, limit=query.limit, codec=codec, key=lambda row: Cursor(row.created_at, row.id)
        )
        await self._audit(session, moderator, "moderation.reports.listed", None, {"count": len(items)})
        return AdminReportPage(items=[summary_of(row) for row in items], next_cursor=next_cursor)

    async def detail(self, session: AsyncSession, moderator: Moderator, report_id: UUID) -> AdminReportDetail:
        report = await self._report(session, report_id)
        await self._audit(session, moderator, "moderation.report.read", report.id, {})
        return await self._detail(session, report)

    async def disable_share_link(
        self, session: AsyncSession, moderator: Moderator, report_id: UUID, request: ReportActionRequest
    ) -> AdminReportDetail:
        report = await self._report(session, report_id, lock=True)
        if self._already(report, "actioned", ModerationAction.DISABLE_SHARE_LINK):
            return await self._detail(session, report)
        if report.subject_type != "share_link" or report.share_link_id is None:
            raise ReportActionNotApplicableError
        block_reason = (request.resolution or reason_label(report.reason))[:BLOCK_REASON_LIMIT]
        blocked = await self._deps.shares.block(session, report.share_link_id, moderator.user_id, block_reason)
        await self._close(
            session, report, Outcome("actioned", ModerationAction.DISABLE_SHARE_LINK, request.resolution), moderator
        )
        await self._audit(
            session,
            moderator,
            "moderation.share_link_disabled",
            report.id,
            {"shareLinkId": str(report.share_link_id), "reason": report.reason, "newlyBlocked": blocked},
        )
        await self._notify(session, report.subject_user_id, "content_disabled", {"Reason": reason_label(report.reason)})
        return await self._detail(session, report)

    async def suspend_owner(
        self, session: AsyncSession, moderator: Moderator, report_id: UUID, request: ReportActionRequest
    ) -> AdminReportDetail:
        report = await self._report(session, report_id, lock=True)
        if self._already(report, "actioned", ModerationAction.SUSPEND_OWNER):
            return await self._detail(session, report)
        suspended = await self._deps.owners.suspend(
            session, report.subject_user_id, moderator.user_id, f"report:{report.reason}", moderator.context
        )
        await self._close(
            session, report, Outcome("actioned", ModerationAction.SUSPEND_OWNER, request.resolution), moderator
        )
        await self._audit(
            session,
            moderator,
            "moderation.owner_suspended",
            report.id,
            {"userId": str(report.subject_user_id), "reason": report.reason, "newlySuspended": suspended},
        )
        if suspended:
            await self._notify(
                session, report.subject_user_id, "account_suspended", {"Reason": reason_label(report.reason)}
            )
        return await self._detail(session, report)

    async def apply_limits(
        self, session: AsyncSession, moderator: Moderator, report_id: UUID, request: ApplyLimitsRequest
    ) -> AdminReportDetail:
        report = await self._report(session, report_id, lock=True)
        if self._already(report, "actioned", ModerationAction.APPLY_LIMITS):
            return await self._detail(session, report)
        hours = request.hours or await self._deps.settings.integer(session, AUTO_LIMIT_HOURS)
        limit = await self._deps.limiter.apply(report.subject_user_id, timedelta(hours=hours), source=MODERATOR_SOURCE)
        await self._close(
            session, report, Outcome("actioned", ModerationAction.APPLY_LIMITS, request.resolution), moderator
        )
        until = limit.until.astimezone(UTC).isoformat(timespec="minutes")
        await self._audit(
            session,
            moderator,
            "moderation.limits_applied",
            report.id,
            {"userId": str(report.subject_user_id), "hours": hours, "limitedUntil": until},
        )
        await self._notify(
            session,
            report.subject_user_id,
            "account_limited",
            {"Until": until_text(until), "Reason": reason_label(report.reason)},
        )
        return await self._detail(session, report)

    async def dismiss(
        self, session: AsyncSession, moderator: Moderator, report_id: UUID, request: ReportActionRequest
    ) -> AdminReportDetail:
        report = await self._report(session, report_id, lock=True)
        if self._already(report, "dismissed", None):
            return await self._detail(session, report)
        await self._close(session, report, Outcome("dismissed", None, request.resolution), moderator)
        await self._audit(session, moderator, "moderation.report_dismissed", report.id, {"reason": report.reason})
        return await self._detail(session, report)

    async def lift_limits(self, session: AsyncSession, moderator: Moderator, user_id: UUID) -> AccountLimitView:
        if await self._deps.owners.owner(session, user_id) is None:
            raise ModeratedUserNotFoundError
        lifted = await self._deps.limiter.lift(user_id)
        await record_moderation(
            self._deps.audit,
            session,
            moderator,
            "moderation.limits_lifted",
            "user",
            str(user_id),
            {"lifted": lifted},
        )
        return AccountLimitView(user_id=user_id, limited_until=None)

    async def unblock_share_link(self, session: AsyncSession, moderator: Moderator, link_id: UUID) -> ShareBlockView:
        if await self._deps.shares.subject(session, link_id) is None:
            raise ShareLinkNotFoundError
        lifted = await self._deps.shares.unblock(session, link_id)
        await record_moderation(
            self._deps.audit,
            session,
            moderator,
            "moderation.share_link_unblocked",
            "share_link",
            str(link_id),
            {"lifted": lifted},
        )
        return ShareBlockView(share_link_id=link_id, blocked=False)

    async def _report(self, session: AsyncSession, report_id: UUID, *, lock: bool = False) -> ContentReport:
        report = await self._deps.reports(session).get(report_id, lock=lock)
        if report is None:
            raise ReportNotFoundError
        return report

    @staticmethod
    def _already(report: ContentReport, status: str, action: ModerationAction | None) -> bool:
        if report.status == "open":
            return False
        if report.status == status and report.action == (action.value if action is not None else None):
            return True
        raise ReportAlreadyHandledError

    async def _close(
        self, session: AsyncSession, report: ContentReport, outcome: Outcome, moderator: Moderator
    ) -> None:
        now = self._deps.clock.now()
        handling = Handling(
            status=outcome.status,
            action=outcome.action.value if outcome.action is not None else None,
            handled_by=moderator.user_id,
            handled_at=now,
            resolution=outcome.resolution,
        )
        if not await self._deps.reports(session).handle(report.id, handling):
            raise ReportAlreadyHandledError
        report.status = handling.status
        report.action = handling.action
        report.handled_by = handling.handled_by
        report.handled_at = handling.handled_at
        report.resolution = handling.resolution

    async def _notify(
        self, session: AsyncSession, user_id: UUID, template: TrustTemplateName, context: dict[str, str]
    ) -> None:
        contact = await self._deps.owners.contact(session, user_id)
        if contact is None:
            logger.info("moderation.owner_without_contact", template=template)
            return
        self._deps.notify(session, contact, template, context)

    async def _detail(self, session: AsyncSession, report: ContentReport) -> AdminReportDetail:
        share = None
        if report.share_link_id is not None:
            subject = await self._deps.shares.subject(session, report.share_link_id)
            if subject is not None:
                share = ShareSubjectView(
                    share_link_id=subject.link_id,
                    slug=subject.slug,
                    url=subject.url,
                    job_id=subject.job_id,
                    job_title=subject.title,
                    voice_id=subject.voice_id,
                    voice_is_cloned=subject.voice_is_cloned,
                    revoked_at=subject.revoked_at,
                    blocked_at=subject.blocked_at,
                    block_reason=subject.block_reason,
                )
        owner_view = None
        owner = await self._deps.owners.owner(session, report.subject_user_id)
        if owner is not None:
            limit = await self._deps.limiter.active(owner.id)
            owner_view = OwnerSummaryView(
                id=owner.id,
                name=owner.name,
                status=owner.status,
                limited_until=limit.until if limit is not None else None,
                prior_reports=await self._deps.reports(session).prior_reports(owner.id, report.id),
            )
        summary = summary_of(report)
        return AdminReportDetail(
            **summary.model_dump(),
            details=report.details,
            reporter_id=report.reporter_id,
            reporter_email=str(report.reporter_email) if report.reporter_email is not None else None,
            handled_by=report.handled_by,
            resolution=report.resolution,
            share=share,
            owner=owner_view,
        )

    async def _audit(
        self,
        session: AsyncSession,
        moderator: Moderator,
        action: str,
        report_id: UUID | None,
        metadata: dict[str, object],
    ) -> None:
        await record_moderation(
            self._deps.audit,
            session,
            moderator,
            action,
            AUDIT_TARGET,
            str(report_id) if report_id is not None else None,
            metadata,
        )


async def record_moderation(  # noqa: PLR0913, PLR0917
    audit: AuditRecorder,
    session: AsyncSession,
    moderator: Moderator,
    action: str,
    target_type: str,
    target_id: str | None,
    metadata: dict[str, object],
) -> None:
    await audit(
        session,
        AuditEvent(
            action=action,
            actor_type=ActorType.ADMIN,
            actor_user_id=moderator.user_id,
            target_type=target_type,
            target_id=target_id,
            metadata=metadata,
        ),
        moderator.context,
    )


class VelocityDetector:
    def __init__(self, deps: ModerationDeps, creators: FastCreatorQuery) -> None:
        self._deps = deps
        self._creators = creators

    async def run(self, session: AsyncSession) -> VelocityResult:
        now = self._deps.clock.now()
        threshold = await self._deps.settings.integer(session, VELOCITY_THRESHOLD)
        auto_limit = await self._deps.settings.boolean(session, AUTO_LIMIT_ENABLED)
        hours = await self._deps.settings.integer(session, AUTO_LIMIT_HOURS)
        store = self._deps.reports(session)
        flagged = 0
        limited = 0
        for creator in await self._creators(session, now - VELOCITY_WINDOW, threshold, VELOCITY_BATCH):
            if await store.recent_velocity_report(creator.user_id, now - VELOCITY_REPORT_COOLDOWN):
                continue
            details = f"{creator.jobs} videos were started in the last hour; the threshold is {threshold}."
            report = await store.insert_velocity_report(creator.user_id, details)
            flagged += 1
            applied = auto_limit and await self._deps.limiter.active(creator.user_id) is None
            if applied:
                limit = await self._deps.limiter.apply(creator.user_id, timedelta(hours=hours), source=VELOCITY_SOURCE)
                limited += 1
                contact = await self._deps.owners.contact(session, creator.user_id)
                if contact is not None:
                    until = until_text(limit.until.astimezone(UTC).isoformat(timespec="minutes"))
                    self._deps.notify(
                        session, contact, "account_limited", {"Until": until, "Reason": reason_label(report.reason)}
                    )
            await self._deps.audit(
                session,
                AuditEvent(
                    action="moderation.velocity_flagged",
                    actor_type=ActorType.SYSTEM,
                    target_type=AUDIT_TARGET,
                    target_id=str(report.id),
                    metadata={"userId": str(creator.user_id), "jobs": creator.jobs, "autoLimited": applied},
                ),
                None,
            )
        if flagged:
            logger.info("moderation.velocity_flagged", flagged=flagged, limited=limited)
        return VelocityResult(flagged=flagged, limited=limited)
