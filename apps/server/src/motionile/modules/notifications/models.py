from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin

SUPPRESSION_REASONS = ("bounce", "complaint", "manual")


class EmailSuppression(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "email_suppressions"
    __table_args__ = (
        UniqueConstraint("email", name="uq_email_suppressions_email"),
        CheckConstraint(r"email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' AND char_length(email) <= 320", name="email_format"),
        CheckConstraint("reason IN ('bounce', 'complaint', 'manual')", name="reason"),
        CheckConstraint(
            "source_event IS NULL OR char_length(source_event) BETWEEN 1 AND 255", name="source_event_length"
        ),
        CheckConstraint("jsonb_typeof(details) = 'object'", name="details_object"),
        Index("ix_email_suppressions_created_at", "created_at"),
        Index("ix_email_suppressions_created_by", "created_by"),
    )

    email: Mapped[str] = mapped_column(CITEXT())
    reason: Mapped[str]
    source_event: Mapped[str | None]
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
