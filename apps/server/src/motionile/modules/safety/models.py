from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.db import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin
from motionile.engine.safety import TEXT_EXCERPT_CHECKS, CheckType, Decision, SubjectType


def sql_values(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


SUBJECT_TYPES: Final = tuple(subject.value for subject in SubjectType)
CHECK_TYPES: Final = tuple(check.value for check in CheckType)
DECISIONS: Final = tuple(decision.value for decision in Decision)
EXCERPT_CHECK_TYPES: Final = tuple(check.value for check in CheckType if check in TEXT_EXCERPT_CHECKS)
REVIEW_STATUSES: Final = ("open", "approved", "rejected")
SUBJECT_TYPE_CHECK: Final = f"subject_type IN ({sql_values(SUBJECT_TYPES)})"


class ModerationEvent(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "moderation_events"
    __table_args__ = (
        CheckConstraint(SUBJECT_TYPE_CHECK, name="subject_type"),
        CheckConstraint(f"check_type IN ({sql_values(CHECK_TYPES)})", name="check_type"),
        CheckConstraint("provider ~ '^[a-z][a-z0-9_]{1,39}$'", name="provider_format"),
        CheckConstraint("model IS NULL OR char_length(model) BETWEEN 1 AND 100", name="model_length"),
        CheckConstraint(f"decision IN ({sql_values(DECISIONS)})", name="decision"),
        CheckConstraint("reason_code IS NULL OR reason_code ~ '^[a-z][a-z0-9_]{1,59}$'", name="reason_code_format"),
        CheckConstraint(
            "top_category IS NULL OR char_length(top_category) BETWEEN 1 AND 64", name="top_category_length"
        ),
        CheckConstraint("jsonb_typeof(category_scores) = 'object'", name="category_scores_object"),
        CheckConstraint("octet_length(content_sha256) = 32", name="content_sha256_length"),
        CheckConstraint("excerpt IS NULL OR char_length(excerpt) BETWEEN 1 AND 200", name="excerpt_length"),
        CheckConstraint(
            f"excerpt IS NULL OR check_type IN ({sql_values(EXCERPT_CHECK_TYPES)})", name="excerpt_text_checks"
        ),
        CheckConstraint("request_id IS NULL OR char_length(request_id) BETWEEN 1 AND 128", name="request_id_length"),
        CheckConstraint("latency_ms IS NULL OR latency_ms >= 0", name="latency_non_negative"),
        Index("ix_moderation_events_user_id_created_at", "user_id", "created_at"),
        Index("ix_moderation_events_subject_type_subject_id_created_at", "subject_type", "subject_id", "created_at"),
        Index("ix_moderation_events_check_type_decision_created_at", "check_type", "decision", "created_at"),
        Index("ix_moderation_events_job_id", "job_id"),
        Index("ix_moderation_events_created_at", "created_at"),
    )

    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    subject_type: Mapped[str]
    subject_id: Mapped[UUID | None]
    check_type: Mapped[str]
    provider: Mapped[str]
    model: Mapped[str | None]
    decision: Mapped[str]
    reason_code: Mapped[str | None]
    top_category: Mapped[str | None]
    category_scores: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    content_sha256: Mapped[bytes]
    excerpt: Mapped[str | None]
    request_id: Mapped[str | None]
    latency_ms: Mapped[int | None] = mapped_column(Integer)


class SafetyReview(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "safety_reviews"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_safety_reviews_event_id"),
        CheckConstraint(SUBJECT_TYPE_CHECK, name="subject_type"),
        CheckConstraint(f"status IN ({sql_values(REVIEW_STATUSES)})", name="status"),
        CheckConstraint("(status = 'open') = (resolved_at IS NULL)", name="resolution_consistent"),
        CheckConstraint("reviewer_id IS NULL OR resolved_at IS NOT NULL", name="reviewer_consistent"),
        CheckConstraint("legal_hold_until IS NULL OR is_restricted", name="legal_hold_restricted"),
        CheckConstraint("notes IS NULL OR char_length(notes) BETWEEN 1 AND 2000", name="notes_length"),
        Index("ix_safety_reviews_status_created_at", "status", "created_at"),
        Index("ix_safety_reviews_user_id_created_at", "user_id", "created_at"),
        Index("ix_safety_reviews_reviewer_id", "reviewer_id"),
        Index("ix_safety_reviews_job_id", "job_id"),
        Index(
            "ix_safety_reviews_legal_hold_until",
            "legal_hold_until",
            postgresql_where=text("legal_hold_until IS NOT NULL"),
        ),
        Index("ix_safety_reviews_resolved_at", "resolved_at", postgresql_where=text("resolved_at IS NOT NULL")),
    )

    event_id: Mapped[UUID] = mapped_column(ForeignKey("moderation_events.id", ondelete="CASCADE"))
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    job_id: Mapped[UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    subject_type: Mapped[str]
    subject_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(server_default=text("'open'"))
    reviewer_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    notes: Mapped[str | None]
    resolved_at: Mapped[datetime | None]
    is_restricted: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    legal_hold_until: Mapped[datetime | None]
