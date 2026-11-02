from datetime import datetime
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.config import get_settings
from motionile.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin

EMBEDDING_DIMENSIONS = get_settings().ai.embedding_dimensions


class Memory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "memories"
    __table_args__ = (
        CheckConstraint("kind IN ('preference', 'fact', 'episodic')", name="kind"),
        CheckConstraint("status IN ('proposed', 'active', 'rejected')", name="status"),
        CheckConstraint("source IN ('user', 'job', 'feedback', 'import')", name="source"),
        CheckConstraint("char_length(content) BETWEEN 1 AND 500", name="content_length"),
        CheckConstraint("source_ref IS NULL OR char_length(source_ref) BETWEEN 1 AND 128", name="source_ref_length"),
        CheckConstraint("(embedding IS NULL) = (model IS NULL)", name="embedding_has_model"),
        Index("ix_memories_user_id_status_created_at", "user_id", "status", "created_at"),
        Index(
            "ix_memories_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str]
    content: Mapped[str]
    status: Mapped[str]
    source: Mapped[str]
    source_ref: Mapped[str | None]
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    model: Mapped[str | None]
    last_used_at: Mapped[datetime | None]
