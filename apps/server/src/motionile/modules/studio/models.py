from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.db import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin

ASPECTS_CHECK = "aspect IN ('16:9', '9:16', '1:1')"
ERROR_CODE_CHECK = "error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]{1,59}$'"
ERROR_MESSAGE_CHECK = "error_message IS NULL OR char_length(error_message) <= 500"


class StudioProject(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "studio_projects"
    __table_args__ = (
        CheckConstraint("char_length(name) BETWEEN 1 AND 120", name="name_length"),
        CheckConstraint(ASPECTS_CHECK, name="aspect"),
        CheckConstraint("fps IN (24, 25, 30, 60)", name="fps"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("duration_ms BETWEEN 0 AND 1800000", name="duration_range"),
        CheckConstraint("jsonb_typeof(document) = 'object'", name="document_object"),
        CheckConstraint("jsonb_typeof(history) = 'object'", name="history_object"),
        Index("ix_studio_projects_user_id_created_at_id", "user_id", "created_at", "id"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str]
    aspect: Mapped[str]
    fps: Mapped[int] = mapped_column(SmallInteger)
    duration_ms: Mapped[int] = mapped_column(Integer, server_default="0")
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    document: Mapped[dict[str, Any]] = mapped_column(JSONB)
    history: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class StudioRevision(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "studio_revisions"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_studio_revisions_project_id_number"),
        CheckConstraint("number >= 1", name="number_positive"),
        CheckConstraint("author IN ('user', 'agent')", name="author"),
        CheckConstraint("kind IN ('create', 'edit', 'undo', 'redo', 'restore')", name="kind"),
        CheckConstraint(
            "(kind IN ('undo', 'redo', 'restore')) = (target_number IS NOT NULL)", name="target_matches_kind"
        ),
        CheckConstraint("target_number IS NULL OR target_number BETWEEN 1 AND number - 1", name="target_earlier"),
        CheckConstraint("char_length(summary) <= 200", name="summary_length"),
        CheckConstraint("op_count BETWEEN 0 AND 2000", name="op_count_range"),
        CheckConstraint("jsonb_typeof(payload) = 'object'", name="payload_object"),
        CheckConstraint("kind <> 'create' OR has_snapshot", name="create_has_snapshot"),
        Index("ix_studio_revisions_user_id", "user_id"),
        Index(
            "ix_studio_revisions_project_id_number_snapshots",
            "project_id",
            "number",
            postgresql_where=text("has_snapshot"),
        ),
    )

    project_id: Mapped[UUID] = mapped_column(ForeignKey("studio_projects.id", ondelete="CASCADE"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    author: Mapped[str]
    kind: Mapped[str]
    target_number: Mapped[int | None] = mapped_column(Integer)
    summary: Mapped[str] = mapped_column(server_default="")
    op_count: Mapped[int] = mapped_column(Integer, server_default="0")
    has_snapshot: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class StudioAsset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "studio_assets"
    __table_args__ = (
        CheckConstraint("source IN ('upload', 'motionile_job')", name="source"),
        CheckConstraint("kind IN ('video', 'audio', 'image')", name="kind"),
        CheckConstraint("status IN ('pending', 'processing', 'ready', 'failed')", name="status"),
        CheckConstraint(
            "transcript_status IN ('none', 'pending', 'ready', 'unavailable', 'limit_reached')",
            name="transcript_status",
        ),
        CheckConstraint("char_length(label) BETWEEN 1 AND 120", name="label_length"),
        CheckConstraint("(source = 'motionile_job') = (source_aspect IS NOT NULL)", name="job_source_consistent"),
        CheckConstraint("source_aspect IS NULL OR source_aspect IN ('16:9', '9:16', '1:1')", name="source_aspect"),
        CheckConstraint("original_extension ~ '^[a-z0-9]{1,8}$'", name="original_extension_format"),
        CheckConstraint("proxy_extension IS NULL OR proxy_extension IN ('mp4', 'm4a')", name="proxy_extension"),
        CheckConstraint("original_size_bytes >= 0", name="original_size_non_negative"),
        CheckConstraint(
            "ai_disclosure IS NULL OR ai_disclosure IN ('ai_assisted', 'realistic_synthetic')", name="ai_disclosure"
        ),
        CheckConstraint(
            "(duration_ms IS NULL OR duration_ms > 0) AND (width IS NULL OR width > 0) "
            "AND (height IS NULL OR height > 0)",
            name="dimensions_positive",
        ),
        CheckConstraint("status <> 'ready' OR duration_ms IS NOT NULL OR kind = 'image'", name="ready_has_duration"),
        CheckConstraint("thumbnail_count BETWEEN 0 AND 20", name="thumbnail_count_range"),
        CheckConstraint("dispatch_attempts BETWEEN 0 AND 20", name="dispatch_attempts_range"),
        CheckConstraint(
            "status NOT IN ('processing', 'ready') OR screened_at IS NOT NULL", name="screened_before_processing"
        ),
        CheckConstraint("status <> 'failed' OR error_code IS NOT NULL", name="failed_has_error"),
        CheckConstraint(ERROR_CODE_CHECK, name="error_code_format"),
        Index("ix_studio_assets_project_id_created_at", "project_id", "created_at"),
        Index("ix_studio_assets_user_id", "user_id"),
        Index("ix_studio_assets_source_job_id", "source_job_id"),
        Index(
            "ix_studio_assets_status_updated_at",
            "status",
            "updated_at",
            postgresql_where=text("status IN ('pending', 'processing')"),
        ),
    )

    project_id: Mapped[UUID] = mapped_column(ForeignKey("studio_projects.id", ondelete="CASCADE"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    source: Mapped[str]
    kind: Mapped[str]
    status: Mapped[str] = mapped_column(server_default=text("'pending'"))
    label: Mapped[str]
    source_job_id: Mapped[UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    source_aspect: Mapped[str | None]
    original_extension: Mapped[str]
    original_size_bytes: Mapped[int] = mapped_column(BigInteger, server_default="0")
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    has_audio: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    proxy_extension: Mapped[str | None]
    thumbnail_count: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    transcript_status: Mapped[str] = mapped_column(server_default=text("'none'"))
    ai_disclosure: Mapped[str | None]
    error_code: Mapped[str | None]
    screened_at: Mapped[datetime | None]
    dispatch_attempts: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    processed_at: Mapped[datetime | None]


class StudioExport(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "studio_exports"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_studio_exports_user_id_idempotency_key"),
        CheckConstraint(
            "status IN ('queued', 'preparing', 'encoding', 'signing', 'storing', 'completed', 'failed', 'cancelled')",
            name="status",
        ),
        CheckConstraint("checkpoint IS NULL OR checkpoint IN ('encoded', 'signed', 'stored')", name="checkpoint"),
        CheckConstraint("resolution IN ('720p', '1080p')", name="resolution"),
        CheckConstraint("source IN ('web', 'mcp')", name="source"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
        CheckConstraint("project_version >= 1", name="project_version_positive"),
        CheckConstraint("duration_ms BETWEEN 1 AND 1800000", name="duration_range"),
        CheckConstraint("width > 0 AND height > 0", name="dimensions_positive"),
        CheckConstraint(
            "credits_estimated >= 0 AND credits_reserved >= 0 AND (credits_charged IS NULL OR credits_charged >= 0)",
            name="credits_non_negative",
        ),
        CheckConstraint(
            "credits_charged IS NULL OR credits_charged <= credits_reserved", name="charge_within_reservation"
        ),
        CheckConstraint("jsonb_typeof(document) = 'object'", name="document_object"),
        CheckConstraint(
            "(status IN ('completed', 'failed', 'cancelled')) = (completed_at IS NOT NULL)",
            name="terminal_has_completed_at",
        ),
        CheckConstraint("status <> 'failed' OR error_code IS NOT NULL", name="failed_has_error"),
        CheckConstraint("status <> 'completed' OR checkpoint = 'stored'", name="completed_is_stored"),
        CheckConstraint(ERROR_CODE_CHECK, name="error_code_format"),
        CheckConstraint(ERROR_MESSAGE_CHECK, name="error_message_length"),
        CheckConstraint(
            "idempotency_key IS NULL OR char_length(idempotency_key) BETWEEN 1 AND 300", name="idempotency_key_length"
        ),
        CheckConstraint(
            "ai_disclosure IS NULL OR ai_disclosure IN ('ai_assisted', 'realistic_synthetic')", name="ai_disclosure"
        ),
        CheckConstraint("c2pa_status IN ('unsigned', 'verified', 'failed')", name="c2pa_status"),
        CheckConstraint("c2pa_trust IS NULL OR c2pa_trust IN ('trusted', 'untrusted')", name="c2pa_trust"),
        CheckConstraint(
            "c2pa_manifest_sha256 IS NULL OR octet_length(c2pa_manifest_sha256) = 32",
            name="c2pa_manifest_sha256_length",
        ),
        CheckConstraint("size_bytes IS NULL OR size_bytes >= 0", name="size_bytes_non_negative"),
        CheckConstraint("sha256 IS NULL OR octet_length(sha256) = 32", name="sha256_length"),
        CheckConstraint("dispatch_attempts BETWEEN 0 AND 20", name="dispatch_attempts_range"),
        CheckConstraint("delivered_at IS NULL OR status = 'completed'", name="delivered_only_when_completed"),
        Index("ix_studio_exports_project_id_created_at", "project_id", "created_at"),
        Index("ix_studio_exports_user_id_created_at_id", "user_id", "created_at", "id"),
        Index(
            "ix_studio_exports_active_updated_at",
            "status",
            "updated_at",
            postgresql_where=text("status NOT IN ('completed', 'failed', 'cancelled')"),
        ),
        Index(
            "ix_studio_exports_undelivered_updated_at",
            "updated_at",
            postgresql_where=text("status = 'completed' AND delivered_at IS NULL"),
        ),
    )

    project_id: Mapped[UUID] = mapped_column(ForeignKey("studio_projects.id", ondelete="CASCADE"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    project_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(server_default=text("'queued'"))
    checkpoint: Mapped[str | None]
    progress: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    resolution: Mapped[str]
    source: Mapped[str]
    duration_ms: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    document: Mapped[dict[str, Any]] = mapped_column(JSONB)
    credits_estimated: Mapped[int] = mapped_column(BigInteger, server_default="0")
    credits_reserved: Mapped[int] = mapped_column(BigInteger, server_default="0")
    credits_charged: Mapped[int | None] = mapped_column(BigInteger)
    idempotency_key: Mapped[str | None]
    ai_disclosure: Mapped[str | None]
    c2pa_status: Mapped[str] = mapped_column(server_default=text("'unsigned'"))
    c2pa_trust: Mapped[str | None]
    c2pa_manifest_sha256: Mapped[bytes | None]
    c2pa_signed_at: Mapped[datetime | None]
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[bytes | None]
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    cancel_requested_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    dispatch_attempts: Mapped[int] = mapped_column(SmallInteger, server_default="0")
