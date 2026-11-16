from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import ColumnElement, TextClause, and_, func, not_, or_, select, text

from motionile.core.idempotency import IdempotencyRecord
from motionile.modules.auth import Session
from motionile.modules.billing import WebhookEvent
from motionile.modules.generation import ShareLink
from motionile.modules.moderation import ContentReport
from motionile.modules.prompts import EvalRun, PromptTemplate
from motionile.modules.safety import SafetyReview
from motionile.modules.support import ContactMessage

BATCH_SIZE: Final = 5000
SESSION_EVIDENCE: Final = timedelta(days=30)
STALE_IDEMPOTENCY_LOCK: Final = timedelta(hours=1)
JOB_EVENT_RETENTION: Final = timedelta(days=90)
WEBHOOK_PAYLOAD_RETENTION: Final = timedelta(days=90)
WEBHOOK_ROW_RETENTION: Final = timedelta(days=8 * 366)
SHARE_LINK_RETENTION: Final = timedelta(days=30)
HANDLED_REPORT_RETENTION: Final = timedelta(days=2 * 365)
CONTACT_MESSAGE_RETENTION: Final = timedelta(days=2 * 365)
EVAL_RUN_RETENTION: Final = timedelta(days=365)
ALLOWED_EVENT_RETENTION: Final = timedelta(days=90)
FLAGGED_EVENT_RETENTION: Final = timedelta(days=400)
RESOLVED_REVIEW_RETENTION: Final = timedelta(days=400)

PURGE_JOB_EVENTS: Final = text(
    "SELECT motionile_purge_job_events(CAST(:as_of AS timestamptz), CAST(:batch AS integer))"
)
PURGE_ALLOWED_MODERATION_EVENTS: Final = text(
    "SELECT motionile_purge_moderation_events(false, CAST(:as_of AS timestamptz), CAST(:batch AS integer))"
)
PURGE_FLAGGED_MODERATION_EVENTS: Final = text(
    "SELECT motionile_purge_moderation_events(true, CAST(:as_of AS timestamptz), CAST(:batch AS integer))"
)

type Condition = Callable[[datetime], ColumnElement[bool]]


@dataclass(frozen=True, slots=True)
class DeleteRule:
    name: str
    model: Any
    condition: Condition


@dataclass(frozen=True, slots=True)
class OwnerPurgeRule:
    name: str
    statement: TextClause


type RetentionRule = DeleteRule | OwnerPurgeRule


@dataclass(frozen=True, slots=True)
class ScrubRule:
    name: str
    condition: Condition


def expired_sessions(now: datetime) -> ColumnElement[bool]:
    cutoff = now - SESSION_EVIDENCE
    return or_(Session.absolute_expires_at < cutoff, Session.revoked_at < cutoff)


def expired_idempotency_records(now: datetime) -> ColumnElement[bool]:
    abandoned = and_(
        IdempotencyRecord.status == "in_progress", IdempotencyRecord.locked_until < now - STALE_IDEMPOTENCY_LOCK
    )
    return or_(IdempotencyRecord.expires_at < now, abandoned)


def scrubbable_webhooks(now: datetime) -> ColumnElement[bool]:
    return and_(
        WebhookEvent.status.in_(("processed", "ignored")),
        WebhookEvent.received_at < now - WEBHOOK_PAYLOAD_RETENTION,
        WebhookEvent.payload != func.jsonb_build_object(),
    )


def old_webhooks(now: datetime) -> ColumnElement[bool]:
    return and_(
        WebhookEvent.status.in_(("processed", "ignored")), WebhookEvent.received_at < now - WEBHOOK_ROW_RETENTION
    )


def expired_share_links(now: datetime) -> ColumnElement[bool]:
    cutoff = now - SHARE_LINK_RETENTION
    return and_(ShareLink.blocked_at.is_(None), or_(ShareLink.expires_at < cutoff, ShareLink.revoked_at < cutoff))


def old_handled_reports(now: datetime) -> ColumnElement[bool]:
    return and_(ContentReport.status != "open", ContentReport.handled_at < now - HANDLED_REPORT_RETENTION)


def old_contact_messages(now: datetime) -> ColumnElement[bool]:
    return ContactMessage.created_at < now - CONTACT_MESSAGE_RETENTION


def old_eval_runs(now: datetime) -> ColumnElement[bool]:
    active = select(PromptTemplate.active_version_id).where(PromptTemplate.active_version_id.is_not(None))
    uses_active = EvalRun.prompt_version_ids.overlap(func.array(active.scalar_subquery()))
    return and_(func.coalesce(EvalRun.finished_at, EvalRun.started_at) < now - EVAL_RUN_RETENTION, not_(uses_active))


def review_not_held(now: datetime) -> ColumnElement[bool]:
    return or_(SafetyReview.legal_hold_until.is_(None), SafetyReview.legal_hold_until <= now)


def old_resolved_safety_reviews(now: datetime) -> ColumnElement[bool]:
    return and_(
        SafetyReview.status != "open",
        SafetyReview.resolved_at < now - RESOLVED_REVIEW_RETENTION,
        review_not_held(now),
    )


DELETE_RULES: Final[tuple[RetentionRule, ...]] = (
    DeleteRule("sessions", Session, expired_sessions),
    DeleteRule("idempotency_records", IdempotencyRecord, expired_idempotency_records),
    OwnerPurgeRule("job_events", PURGE_JOB_EVENTS),
    DeleteRule("webhook_events", WebhookEvent, old_webhooks),
    DeleteRule("share_links", ShareLink, expired_share_links),
    DeleteRule("content_reports", ContentReport, old_handled_reports),
    DeleteRule("contact_messages", ContactMessage, old_contact_messages),
    DeleteRule("eval_runs", EvalRun, old_eval_runs),
    DeleteRule("safety_reviews", SafetyReview, old_resolved_safety_reviews),
    OwnerPurgeRule("moderation_events_allowed", PURGE_ALLOWED_MODERATION_EVENTS),
    OwnerPurgeRule("moderation_events_flagged", PURGE_FLAGGED_MODERATION_EVENTS),
)
SCRUB_RULES: Final[tuple[ScrubRule, ...]] = (ScrubRule("webhook_payloads", scrubbable_webhooks),)
