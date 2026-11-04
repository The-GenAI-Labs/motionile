from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, text
from sqlalchemy.dialects.postgresql import CITEXT, INET
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin

REPORT_SUBJECT_TYPES = ("share_link", "voice", "account")
REPORT_SOURCES = ("user", "system")
REPORT_REASONS = (
    "sexual_content",
    "violence",
    "hate_or_harassment",
    "misinformation",
    "copyright",
    "privacy",
    "spam_or_scam",
    "voice_misuse",
    "job_velocity",
    "other",
)
REPORT_STATUSES = ("open", "actioned", "dismissed")
REPORT_ACTIONS = ("share_link_disabled", "owner_suspended", "voice_disabled", "limits_applied")


def sql_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


class ContentReport(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "content_reports"
    __table_args__ = (
        CheckConstraint(f"subject_type IN ({sql_list(REPORT_SUBJECT_TYPES)})", name="subject_type"),
        CheckConstraint(
            "(subject_type <> 'share_link' OR voice_id IS NULL) "
            "AND (subject_type <> 'voice' OR (share_link_id IS NULL AND job_id IS NULL)) "
            "AND (subject_type <> 'account' OR (share_link_id IS NULL AND voice_id IS NULL))",
            name="subject_columns",
        ),
        CheckConstraint(f"source IN ({sql_list(REPORT_SOURCES)})", name="source"),
        CheckConstraint(f"reason IN ({sql_list(REPORT_REASONS)})", name="reason"),
        CheckConstraint(
            "(source = 'system') = (reason = 'job_velocity') AND (source = 'user' OR (subject_type = 'account' "
            "AND reporter_id IS NULL AND reporter_email IS NULL AND reporter_ip IS NULL))",
            name="source_consistent",
        ),
        CheckConstraint("details IS NULL OR char_length(details) BETWEEN 1 AND 2000", name="details_length"),
        CheckConstraint(
            r"reporter_email IS NULL OR (reporter_email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' "
            "AND char_length(reporter_email) <= 320)",
            name="reporter_email_format",
        ),
        CheckConstraint(f"status IN ({sql_list(REPORT_STATUSES)})", name="status"),
        CheckConstraint(f"action IS NULL OR action IN ({sql_list(REPORT_ACTIONS)})", name="action"),
        CheckConstraint("(status = 'actioned') = (action IS NOT NULL)", name="action_consistent"),
        CheckConstraint(
            "(status = 'open') = (handled_at IS NULL) AND (handled_by IS NULL OR handled_at IS NOT NULL)",
            name="handled_consistent",
        ),
        CheckConstraint("resolution IS NULL OR char_length(resolution) BETWEEN 1 AND 2000", name="resolution_length"),
        Index("ix_content_reports_status_created_at", "status", "created_at"),
        Index("ix_content_reports_subject_user_id_created_at", "subject_user_id", "created_at"),
        Index("ix_content_reports_share_link_id", "share_link_id"),
        Index("ix_content_reports_job_id", "job_id"),
        Index("ix_content_reports_voice_id", "voice_id"),
        Index("ix_content_reports_reporter_id", "reporter_id"),
        Index("ix_content_reports_handled_by", "handled_by"),
        Index("ix_content_reports_handled_at", "handled_at", postgresql_where=text("handled_at IS NOT NULL")),
    )

    subject_type: Mapped[str]
    share_link_id: Mapped[UUID | None] = mapped_column(ForeignKey("share_links.id", ondelete="SET NULL"))
    job_id: Mapped[UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    voice_id: Mapped[UUID | None] = mapped_column(ForeignKey("voices.id", ondelete="SET NULL"))
    subject_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    reporter_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    source: Mapped[str]
    reason: Mapped[str]
    details: Mapped[str | None]
    reporter_email: Mapped[str | None] = mapped_column(CITEXT())
    reporter_ip: Mapped[str | None] = mapped_column(INET())
    status: Mapped[str] = mapped_column(server_default="open")
    action: Mapped[str | None]
    handled_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    handled_at: Mapped[datetime | None]
    resolution: Mapped[str | None]
