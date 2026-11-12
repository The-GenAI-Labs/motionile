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
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin


class PlatformSpec(TimestampMixin, Base):
    __tablename__ = "platform_specs"
    __table_args__ = (
        CheckConstraint("platform ~ '^[a-z][a-z0-9_]{0,39}$'", name="platform_format"),
        CheckConstraint("char_length(display_name) BETWEEN 1 AND 80", name="display_name"),
        CheckConstraint("kind IN ('oauth', 'api_key')", name="kind"),
        CheckConstraint("content_kind IN ('video', 'article')", name="content_kind"),
        CheckConstraint(
            "aspects <@ ARRAY['16:9', '9:16', '1:1']::text[] AND cardinality(aspects) >= 1", name="aspects_valid"
        ),
        CheckConstraint(
            "max_duration_ms > 0 AND max_size_bytes > 0 AND caption_max_chars > 0 AND rate_limit_per_hour > 0",
            name="limits_positive",
        ),
        CheckConstraint("min_duration_ms >= 0 AND min_duration_ms <= max_duration_ms", name="duration_range"),
        CheckConstraint(
            "(title_max_chars IS NULL OR title_max_chars > 0) AND (hashtag_max IS NULL OR hashtag_max >= 0) "
            "AND (rate_limit_per_day IS NULL OR rate_limit_per_day > 0) "
            "AND (account_limit_per_day IS NULL OR account_limit_per_day > 0)",
            name="optional_limits",
        ),
        CheckConstraint(
            "counting_method IN ('characters', 'utf16', 'graphemes', 'bytes', 'x_weighted')", name="counting_method"
        ),
        CheckConstraint("cardinality(required_settings) <= 20", name="required_settings_size"),
        CheckConstraint("api_version IS NULL OR char_length(api_version) BETWEEN 1 AND 40", name="api_version_length"),
        CheckConstraint("seed_revision >= 0 AND version >= 1", name="revisions"),
        CheckConstraint("jsonb_typeof(metadata) = 'object'", name="metadata_object"),
    )

    platform: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str]
    kind: Mapped[str]
    content_kind: Mapped[str]
    is_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    aspects: Mapped[list[str]] = mapped_column(ARRAY(Text))
    min_duration_ms: Mapped[int] = mapped_column(Integer, server_default="0")
    max_duration_ms: Mapped[int] = mapped_column(Integer)
    max_size_bytes: Mapped[int] = mapped_column(BigInteger)
    caption_max_chars: Mapped[int] = mapped_column(Integer)
    title_max_chars: Mapped[int | None] = mapped_column(Integer)
    hashtag_max: Mapped[int | None] = mapped_column(Integer)
    counting_method: Mapped[str] = mapped_column(server_default="characters")
    rate_limit_per_hour: Mapped[int] = mapped_column(Integer)
    rate_limit_per_day: Mapped[int | None] = mapped_column(Integer)
    account_limit_per_day: Mapped[int | None] = mapped_column(Integer)
    required_settings: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    api_version: Mapped[str | None]
    seed_revision: Mapped[int] = mapped_column(Integer, server_default="0")
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, server_default=text("'{}'::jsonb"))


class ConnectedAccount(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "connected_accounts"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "platform",
            "external_account_id",
            name="uq_connected_accounts_user_id_platform_external_account_id",
        ),
        CheckConstraint("status IN ('active', 'expired', 'revoked', 'error', 'disconnected')", name="status"),
        CheckConstraint("char_length(external_account_id) BETWEEN 1 AND 255", name="external_id_length"),
        CheckConstraint(
            "provider_user_id IS NULL OR char_length(provider_user_id) BETWEEN 1 AND 255",
            name="provider_user_id_length",
        ),
        CheckConstraint("account_type IS NULL OR account_type ~ '^[a-z][a-z0-9_]{1,39}$'", name="account_type_format"),
        CheckConstraint(
            "(handle IS NULL OR char_length(handle) <= 255) "
            "AND (display_name IS NULL OR char_length(display_name) <= 255) "
            "AND (avatar_url IS NULL OR char_length(avatar_url) <= 2048)",
            name="profile_length",
        ),
        CheckConstraint("cardinality(scopes) <= 50", name="scopes_size"),
        CheckConstraint("last_error IS NULL OR char_length(last_error) <= 500", name="last_error_length"),
        CheckConstraint("refresh_failures >= 0", name="refresh_failures"),
        CheckConstraint("(status = 'disconnected') = (disconnected_at IS NOT NULL)", name="disconnected_consistent"),
        CheckConstraint("jsonb_typeof(metadata) = 'object'", name="metadata_object"),
        Index("ix_connected_accounts_platform", "platform"),
        Index(
            "ix_connected_accounts_platform_provider_user_id",
            "platform",
            "provider_user_id",
            postgresql_where=text("provider_user_id IS NOT NULL"),
        ),
        Index(
            "ix_connected_accounts_status_token_expires_at",
            "status",
            "token_expires_at",
            postgresql_where=text("status = 'active'"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    platform: Mapped[str] = mapped_column(ForeignKey("platform_specs.platform", ondelete="RESTRICT"))
    external_account_id: Mapped[str]
    provider_user_id: Mapped[str | None]
    account_type: Mapped[str | None]
    handle: Mapped[str | None]
    display_name: Mapped[str | None]
    avatar_url: Mapped[str | None]
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    status: Mapped[str] = mapped_column(server_default="active")
    token_expires_at: Mapped[datetime | None]
    last_validated_at: Mapped[datetime | None]
    last_error: Mapped[str | None]
    refresh_failures: Mapped[int] = mapped_column(Integer, server_default="0")
    disconnected_at: Mapped[datetime | None]
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, server_default=text("'{}'::jsonb"))


class AccountCredential(TimestampMixin, Base):
    __tablename__ = "account_credentials"
    __table_args__ = (
        CheckConstraint("octet_length(nonce) = 12", name="nonce_length"),
        CheckConstraint("octet_length(ciphertext) > 16", name="ciphertext_length"),
        CheckConstraint("key_version >= 1", name="key_version_positive"),
        Index("ix_account_credentials_key_version", "key_version"),
    )

    connected_account_id: Mapped[UUID] = mapped_column(
        ForeignKey("connected_accounts.id", ondelete="CASCADE"), primary_key=True
    )
    ciphertext: Mapped[bytes]
    nonce: Mapped[bytes]
    key_version: Mapped[int] = mapped_column(Integer)


class Publication(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "publications"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'scheduled', 'publishing', 'completed', 'partially_failed', 'failed', 'cancelled')",
            name="status",
        ),
        CheckConstraint("status <> 'scheduled' OR scheduled_at IS NOT NULL", name="scheduled_has_time"),
        CheckConstraint("master_caption IS NULL OR char_length(master_caption) <= 5000", name="master_caption_length"),
        CheckConstraint("char_length(timezone) BETWEEN 1 AND 64", name="timezone_length"),
        CheckConstraint(
            "(completed_at IS NOT NULL) = (status IN ('completed', 'partially_failed', 'failed'))",
            name="completed_consistent",
        ),
        CheckConstraint("(cancelled_at IS NOT NULL) = (status = 'cancelled')", name="cancelled_consistent"),
        Index("ix_publications_user_id_created_at", "user_id", "created_at"),
        Index("ix_publications_user_id_created_at_id", "user_id", "created_at", "id"),
        Index("ix_publications_job_id", "job_id"),
        Index("ix_publications_status_created_at", "status", "created_at"),
        Index("ix_publications_scheduled_at", "scheduled_at", postgresql_where=text("status = 'scheduled'")),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    master_caption: Mapped[str | None]
    scheduled_at: Mapped[datetime | None]
    timezone: Mapped[str] = mapped_column(server_default="UTC")
    status: Mapped[str] = mapped_column(server_default="draft")
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    cancelled_at: Mapped[datetime | None]


class PublicationTarget(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "publication_targets"
    __table_args__ = (
        UniqueConstraint(
            "publication_id", "connected_account_id", name="uq_publication_targets_publication_id_connected_account_id"
        ),
        CheckConstraint(
            "status IN ('pending', 'uploading', 'publishing', 'published', 'unknown', 'failed', 'cancelled')",
            name="status",
        ),
        CheckConstraint("(status = 'published') = (published_at IS NOT NULL)", name="published_consistent"),
        CheckConstraint("attempts >= 0 AND reconcile_attempts >= 0", name="attempts_non_negative"),
        CheckConstraint("jsonb_typeof(settings) = 'object'", name="settings_object"),
        CheckConstraint("jsonb_typeof(state) = 'object'", name="state_object"),
        CheckConstraint("article IS NULL OR jsonb_typeof(article) = 'object'", name="article_object"),
        CheckConstraint("aspect IN ('16:9', '9:16', '1:1')", name="aspect"),
        CheckConstraint(
            "error_class IS NULL OR error_class IN ('auth', 'rate_limited', 'validation', 'transient', 'rejected')",
            name="error_class",
        ),
        CheckConstraint(
            "resolution IS NULL OR resolution IN ('fetch_status', 'user_marked_published', 'user_retried')",
            name="resolution",
        ),
        CheckConstraint(
            "(title IS NULL OR char_length(title) <= 300) AND (caption IS NULL OR char_length(caption) <= 20000)",
            name="text_length",
        ),
        CheckConstraint(
            "(external_post_id IS NULL OR char_length(external_post_id) <= 255) "
            "AND (external_url IS NULL OR char_length(external_url) <= 2048)",
            name="external_length",
        ),
        CheckConstraint("last_error IS NULL OR char_length(last_error) <= 2000", name="last_error_length"),
        CheckConstraint(
            "last_error_code IS NULL OR last_error_code ~ '^[a-z][a-z0-9_]{1,59}$'", name="last_error_code_format"
        ),
        CheckConstraint("cardinality(hashtags) <= 100", name="hashtags_size"),
        CheckConstraint("cardinality(depends_on) <= 12", name="depends_on_size"),
        CheckConstraint("NOT (id = ANY(depends_on))", name="depends_not_self"),
        CheckConstraint(
            "credits_reserved >= 0 AND credits_charged >= 0 AND credits_charged <= credits_reserved",
            name="credits_range",
        ),
        CheckConstraint("status <> 'unknown' OR unknown_since IS NOT NULL", name="unknown_has_time"),
        CheckConstraint(
            "ai_disclosure_method IS NULL OR ai_disclosure_method IN ('platform_field', 'caption_line', "
            "'article_line', 'content_credentials', 'creator_in_app')",
            name="ai_disclosure_method",
        ),
        CheckConstraint("NOT ai_disclosure_required OR ai_disclosure_applied", name="ai_disclosure_required_applied"),
        CheckConstraint(
            "ai_disclosure_applied = (ai_disclosure_method IS NOT NULL)", name="ai_disclosure_method_consistent"
        ),
        Index("ix_publication_targets_connected_account_id", "connected_account_id"),
        Index("ix_publication_targets_platform", "platform"),
        Index("ix_publication_targets_rendition_id", "rendition_id"),
        Index(
            "ix_publication_targets_status_last_attempt_at",
            "status",
            "last_attempt_at",
            postgresql_where=text("status IN ('uploading', 'publishing', 'unknown')"),
        ),
        Index(
            "ix_publication_targets_sweep_updated_at_id",
            "updated_at",
            "id",
            postgresql_where=text("status IN ('pending', 'uploading', 'publishing', 'unknown')"),
        ),
    )

    publication_id: Mapped[UUID] = mapped_column(ForeignKey("publications.id", ondelete="CASCADE"))
    connected_account_id: Mapped[UUID] = mapped_column(
        ForeignKey("connected_accounts.id", ondelete="NO ACTION", deferrable=True, initially="DEFERRED")
    )
    platform: Mapped[str] = mapped_column(ForeignKey("platform_specs.platform", ondelete="RESTRICT"))
    aspect: Mapped[str]
    rendition_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("renditions.id", ondelete="NO ACTION", deferrable=True, initially="DEFERRED")
    )
    title: Mapped[str | None]
    caption: Mapped[str | None]
    hashtags: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    article: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    depends_on: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid()), server_default=text("'{}'"))
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(server_default="pending")
    external_post_id: Mapped[str | None]
    external_url: Mapped[str | None]
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    last_error: Mapped[str | None]
    last_error_code: Mapped[str | None]
    error_class: Mapped[str | None]
    next_attempt_at: Mapped[datetime | None]
    last_attempt_at: Mapped[datetime | None]
    unknown_since: Mapped[datetime | None]
    reconcile_attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    resolution: Mapped[str | None]
    published_at: Mapped[datetime | None]
    credits_reserved: Mapped[int] = mapped_column(BigInteger, server_default="0")
    credits_charged: Mapped[int] = mapped_column(BigInteger, server_default="0")
    reservation_id: Mapped[UUID | None]
    ai_disclosure_required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    ai_disclosure_applied: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    ai_disclosure_method: Mapped[str | None]
