from datetime import datetime
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.config import get_settings
from motionile.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin

EMBEDDING_DIMENSIONS = get_settings().ai.embedding_dimensions


class RagSource(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "rag_sources"
    __table_args__ = (
        CheckConstraint("kind IN ('url', 'document', 'web')", name="kind"),
        CheckConstraint("status IN ('pending', 'ingesting', 'ready', 'failed')", name="status"),
        CheckConstraint(
            "(kind = 'url' AND uri IS NOT NULL) "
            "OR (kind = 'document' AND asset_id IS NOT NULL) "
            "OR (kind = 'web' AND uri IS NOT NULL AND job_id IS NOT NULL)",
            name="shape",
        ),
        CheckConstraint("(kind = 'web') = (job_id IS NOT NULL)", name="web_has_job"),
        CheckConstraint("kind <> 'web' OR expires_at IS NOT NULL", name="web_expires"),
        CheckConstraint("content_sha256 IS NULL OR octet_length(content_sha256) = 32", name="content_sha256_length"),
        CheckConstraint("uri IS NULL OR char_length(uri) <= 2048", name="uri_length"),
        CheckConstraint("title IS NULL OR char_length(title) BETWEEN 1 AND 500", name="title_length"),
        CheckConstraint("content_type IS NULL OR char_length(content_type) <= 255", name="content_type_length"),
        CheckConstraint("byte_size IS NULL OR byte_size >= 0", name="byte_size_non_negative"),
        CheckConstraint("chunk_count >= 0", name="chunk_count_non_negative"),
        CheckConstraint("token_count >= 0", name="token_count_non_negative"),
        CheckConstraint("error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]{1,59}$'", name="error_code_format"),
        CheckConstraint("error IS NULL OR char_length(error) <= 2000", name="error_length"),
        UniqueConstraint("id", "user_id", name="uq_rag_sources_id_user_id"),
        Index("ix_rag_sources_user_id_created_at", "user_id", "created_at"),
        Index("ix_rag_sources_asset_id", "asset_id"),
        Index("ix_rag_sources_job_id", "job_id"),
        Index(
            "ix_rag_sources_user_id_content_sha256",
            "user_id",
            "content_sha256",
            unique=True,
            postgresql_where=text("job_id IS NULL AND content_sha256 IS NOT NULL"),
        ),
        Index(
            "ix_rag_sources_user_id_uri",
            "user_id",
            "uri",
            unique=True,
            postgresql_where=text("kind = 'url'"),
        ),
        Index(
            "ix_rag_sources_expires_at",
            "expires_at",
            postgresql_where=text("expires_at IS NOT NULL"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    kind: Mapped[str]
    uri: Mapped[str | None]
    title: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default=text("'pending'"))
    content_sha256: Mapped[bytes | None]
    asset_id: Mapped[UUID | None] = mapped_column(ForeignKey("assets.id", ondelete="NO ACTION"))
    content_type: Mapped[str | None]
    byte_size: Mapped[int | None] = mapped_column(BigInteger)
    chunk_count: Mapped[int] = mapped_column(Integer, server_default="0")
    token_count: Mapped[int] = mapped_column(Integer, server_default="0")
    error_code: Mapped[str | None]
    error: Mapped[str | None]
    fetched_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]


class RagChunk(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "rag_chunks"
    __table_args__ = (
        UniqueConstraint("source_id", "position", name="uq_rag_chunks_source_id_position"),
        ForeignKeyConstraint(
            ["source_id", "user_id"],
            ["rag_sources.id", "rag_sources.user_id"],
            name="fk_rag_chunks_source_id_user_id_rag_sources",
            ondelete="CASCADE",
        ),
        CheckConstraint("position >= 0", name="position_non_negative"),
        CheckConstraint("token_count > 0", name="token_count_positive"),
        CheckConstraint("char_length(content) BETWEEN 1 AND 20000", name="content_length"),
        CheckConstraint("heading IS NULL OR char_length(heading) BETWEEN 1 AND 500", name="heading_length"),
        Index("ix_rag_chunks_user_id", "user_id"),
        Index("ix_rag_chunks_content_tsv", "content_tsv", postgresql_using="gin"),
        Index(
            "ix_rag_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    source_id: Mapped[UUID]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    heading: Mapped[str | None]
    content: Mapped[str]
    token_count: Mapped[int] = mapped_column(Integer)
    flagged: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    model: Mapped[str]
    content_tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', content)", persisted=True), deferred=True
    )
