from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index
from sqlalchemy.dialects.postgresql import CITEXT, INET
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin

CONTACT_MESSAGE_STATUSES = ("new", "handled", "spam")


class ContactMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "contact_messages"
    __table_args__ = (
        CheckConstraint("status IN ('new', 'handled', 'spam')", name="status"),
        CheckConstraint(
            "(status = 'new') = (handled_at IS NULL) AND (handled_by IS NULL OR handled_at IS NOT NULL)",
            name="handled_consistent",
        ),
        CheckConstraint("char_length(name) BETWEEN 1 AND 120", name="name_length"),
        CheckConstraint(r"email ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' AND char_length(email) <= 320", name="email_format"),
        CheckConstraint("char_length(subject) BETWEEN 1 AND 200", name="subject_length"),
        CheckConstraint("char_length(body) BETWEEN 1 AND 5000", name="body_length"),
        CheckConstraint("user_agent IS NULL OR char_length(user_agent) <= 512", name="user_agent_length"),
        Index("ix_contact_messages_status_created_at", "status", "created_at"),
        Index("ix_contact_messages_created_at", "created_at"),
        Index("ix_contact_messages_user_id", "user_id"),
        Index("ix_contact_messages_handled_by", "handled_by"),
    )

    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str]
    email: Mapped[str] = mapped_column(CITEXT())
    subject: Mapped[str]
    body: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="new")
    handled_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    handled_at: Mapped[datetime | None]
    ip: Mapped[str | None] = mapped_column(INET())
    user_agent: Mapped[str | None]
