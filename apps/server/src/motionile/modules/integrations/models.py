from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin

INTEGRATION_SCOPES = (
    "catalog:read",
    "skills:read",
    "videos:read",
    "videos:create",
    "videos:manage",
    "credits:read",
    "knowledge:read",
    "knowledge:write",
    "memory:read",
    "memory:write",
    "publishing:read",
    "publishing:write",
    "studio:read",
    "studio:write",
)
GRANT_REVOKE_REASONS = (
    "user",
    "admin",
    "client",
    "reuse_detected",
    "client_blocked",
    "user_suspended",
    "user_deleted",
    "scope_ceiling",
)
TOKEN_ENDPOINT_AUTH_METHODS = ("none", "client_secret_post", "client_secret_basic", "private_key_jwt")
SECRET_AUTH_METHODS = ("client_secret_post", "client_secret_basic")
USAGE_REFERENCE_TYPES = ("job", "publication", "publication_target", "studio_export")


def sql_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


SCOPES_ARRAY = f"ARRAY[{sql_list(INTEGRATION_SCOPES)}]::text[]"


class ApiKey(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "api_keys"
    __table_args__ = (
        UniqueConstraint("prefix", name="uq_api_keys_prefix"),
        UniqueConstraint("key_hash", name="uq_api_keys_key_hash"),
        CheckConstraint("char_length(name) BETWEEN 1 AND 64", name="name_length"),
        CheckConstraint("prefix ~ '^mtl_[a-z0-9]{8}$'", name="prefix_format"),
        CheckConstraint("octet_length(key_hash) = 32", name="key_hash_length"),
        CheckConstraint("cardinality(scopes) >= 1", name="scopes_not_empty"),
        CheckConstraint(f"scopes <@ {SCOPES_ARRAY}", name="scopes_valid"),
        CheckConstraint(
            "daily_credit_limit IS NULL OR daily_credit_limit >= 0", name="daily_credit_limit_non_negative"
        ),
        Index("ix_api_keys_user_id_created_at", "user_id", "created_at"),
        Index("ix_api_keys_expires_at", "expires_at", postgresql_where=text("expires_at IS NOT NULL")),
        Index("ix_api_keys_revoked_at", "revoked_at", postgresql_where=text("revoked_at IS NOT NULL")),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str]
    prefix: Mapped[str]
    key_hash: Mapped[bytes]
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text))
    daily_credit_limit: Mapped[int | None] = mapped_column(BigInteger)
    last_used_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class McpClient(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "mcp_clients"
    __table_args__ = (
        UniqueConstraint("client_id", name="uq_mcp_clients_client_id"),
        CheckConstraint("char_length(client_id) BETWEEN 1 AND 2048", name="client_id_length"),
        CheckConstraint("registration_type IN ('dynamic', 'metadata_document', 'manual')", name="registration_type"),
        CheckConstraint(
            r"registration_type <> 'metadata_document' OR client_id ~ '^https://[^/\s]+/[^#\s]+$'",
            name="metadata_document_url",
        ),
        CheckConstraint("char_length(name) BETWEEN 1 AND 200", name="name_length"),
        CheckConstraint(
            "(client_uri IS NULL OR char_length(client_uri) BETWEEN 1 AND 2048) "
            "AND (logo_uri IS NULL OR char_length(logo_uri) BETWEEN 1 AND 2048)",
            name="uri_length",
        ),
        CheckConstraint("cardinality(redirect_uris) BETWEEN 1 AND 20", name="redirect_uris_size"),
        CheckConstraint(
            "cardinality(grant_types) >= 1 AND grant_types <@ ARRAY['authorization_code', 'refresh_token']::text[]",
            name="grant_types_valid",
        ),
        CheckConstraint(
            f"token_endpoint_auth_method IN ({sql_list(TOKEN_ENDPOINT_AUTH_METHODS)})",
            name="token_endpoint_auth_method",
        ),
        CheckConstraint(
            "client_secret_hash IS NULL OR octet_length(client_secret_hash) = 32", name="client_secret_hash_length"
        ),
        CheckConstraint(
            f"(token_endpoint_auth_method IN ({sql_list(SECRET_AUTH_METHODS)})) = (client_secret_hash IS NOT NULL)",
            name="secret_matches_type",
        ),
        CheckConstraint(
            "(token_endpoint_auth_method = 'private_key_jwt') = (jwks_uri IS NOT NULL)", name="jwks_matches_type"
        ),
        CheckConstraint(
            "token_endpoint_auth_method <> 'private_key_jwt' OR registration_type = 'metadata_document'",
            name="private_key_jwt_document_only",
        ),
        CheckConstraint(
            r"jwks_uri IS NULL OR (char_length(jwks_uri) BETWEEN 1 AND 2048 AND jwks_uri ~ '^https://[^#\s]+$')",
            name="jwks_uri_format",
        ),
        CheckConstraint(
            f"allowed_scopes IS NULL OR (cardinality(allowed_scopes) >= 1 AND allowed_scopes <@ {SCOPES_ARRAY})",
            name="allowed_scopes_valid",
        ),
        CheckConstraint(
            "(software_id IS NULL OR char_length(software_id) BETWEEN 1 AND 255) "
            "AND (software_version IS NULL OR char_length(software_version) BETWEEN 1 AND 64)",
            name="software_length",
        ),
        CheckConstraint("jsonb_typeof(metadata) = 'object'", name="metadata_object"),
        CheckConstraint(
            "metadata_expires_at IS NULL "
            "OR (metadata_fetched_at IS NOT NULL AND metadata_expires_at >= metadata_fetched_at)",
            name="metadata_cache_consistent",
        ),
        CheckConstraint(
            "(blocked_at IS NULL) = (block_reason IS NULL) AND (blocked_by IS NULL OR blocked_at IS NOT NULL)",
            name="block_consistent",
        ),
        CheckConstraint(
            "block_reason IS NULL OR char_length(block_reason) BETWEEN 1 AND 500", name="block_reason_length"
        ),
        Index("ix_mcp_clients_created_at", "created_at"),
        Index("ix_mcp_clients_blocked_by", "blocked_by"),
        Index("ix_mcp_clients_created_by", "created_by"),
        Index("ix_mcp_clients_registration_type_last_used_at", "registration_type", "last_used_at"),
    )

    client_id: Mapped[str]
    registration_type: Mapped[str]
    name: Mapped[str]
    client_uri: Mapped[str | None]
    logo_uri: Mapped[str | None]
    redirect_uris: Mapped[list[str]] = mapped_column(ARRAY(Text))
    grant_types: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{authorization_code,refresh_token}'")
    )
    token_endpoint_auth_method: Mapped[str] = mapped_column(server_default="none")
    client_secret_hash: Mapped[bytes | None]
    jwks_uri: Mapped[str | None]
    allowed_scopes: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    software_id: Mapped[str | None]
    software_version: Mapped[str | None]
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, server_default=text("'{}'::jsonb"))
    metadata_fetched_at: Mapped[datetime | None]
    metadata_expires_at: Mapped[datetime | None]
    is_verified: Mapped[bool] = mapped_column(server_default=text("false"))
    blocked_at: Mapped[datetime | None]
    blocked_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    block_reason: Mapped[str | None]
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    registration_ip: Mapped[str | None] = mapped_column(INET())
    last_used_at: Mapped[datetime | None]


class McpGrant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "mcp_grants"
    __table_args__ = (
        CheckConstraint("cardinality(scopes) >= 1", name="scopes_not_empty"),
        CheckConstraint(f"scopes <@ {SCOPES_ARRAY}", name="scopes_valid"),
        CheckConstraint(
            r"char_length(resource) BETWEEN 1 AND 2048 AND resource ~ '^https?://[^#\s]+$'",
            name="resource_format",
        ),
        CheckConstraint("daily_credit_limit >= 0", name="daily_credit_limit_non_negative"),
        CheckConstraint(
            f"revoke_reason IS NULL OR revoke_reason IN ({sql_list(GRANT_REVOKE_REASONS)})", name="revoke_reason"
        ),
        CheckConstraint("(revoked_at IS NULL) = (revoke_reason IS NULL)", name="revocation_consistent"),
        Index(
            "ix_mcp_grants_user_id_client_id",
            "user_id",
            "client_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_mcp_grants_user_id_created_at", "user_id", "created_at"),
        Index("ix_mcp_grants_client_id", "client_id"),
        Index("ix_mcp_grants_expires_at", "expires_at"),
        Index("ix_mcp_grants_revoked_at", "revoked_at", postgresql_where=text("revoked_at IS NOT NULL")),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    client_id: Mapped[UUID] = mapped_column(ForeignKey("mcp_clients.id", ondelete="CASCADE"))
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text))
    resource: Mapped[str]
    daily_credit_limit: Mapped[int] = mapped_column(BigInteger)
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    revoke_reason: Mapped[str | None]
    expires_at: Mapped[datetime]


class McpRefreshToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "mcp_refresh_tokens"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_mcp_refresh_tokens_token_hash"),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
        CheckConstraint("idle_expires_at <= absolute_expires_at", name="expiry_order"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="not_own_parent"),
        Index("ix_mcp_refresh_tokens_grant_id", "grant_id"),
        Index("ix_mcp_refresh_tokens_parent_id", "parent_id"),
        Index("ix_mcp_refresh_tokens_absolute_expires_at", "absolute_expires_at"),
    )

    grant_id: Mapped[UUID] = mapped_column(ForeignKey("mcp_grants.id", ondelete="CASCADE"))
    token_hash: Mapped[bytes]
    parent_id: Mapped[UUID | None] = mapped_column(ForeignKey("mcp_refresh_tokens.id", ondelete="SET NULL"))
    rotated_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    idle_expires_at: Mapped[datetime]
    absolute_expires_at: Mapped[datetime]


class IntegrationUsage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "integration_usage"
    __table_args__ = (
        UniqueConstraint("reference_type", "reference_id", name="uq_integration_usage_reference_type_reference_id"),
        CheckConstraint("num_nonnulls(mcp_grant_id, api_key_id) = 1", name="principal"),
        CheckConstraint("tool ~ '^[a-z][a-z0-9_]{0,63}$'", name="tool_format"),
        CheckConstraint(f"reference_type IN ({sql_list(USAGE_REFERENCE_TYPES)})", name="reference_type"),
        CheckConstraint("status IN ('reserved', 'committed', 'released')", name="status"),
        CheckConstraint("credits >= 0 AND (charged IS NULL OR charged BETWEEN 0 AND credits)", name="credits_range"),
        CheckConstraint("(status = 'committed') = (charged IS NOT NULL)", name="charged_consistent"),
        Index("ix_integration_usage_mcp_grant_id_created_at", "mcp_grant_id", "created_at"),
        Index("ix_integration_usage_api_key_id_created_at", "api_key_id", "created_at"),
        Index("ix_integration_usage_user_id", "user_id"),
        Index("ix_integration_usage_created_at", "created_at"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    mcp_grant_id: Mapped[UUID | None] = mapped_column(ForeignKey("mcp_grants.id", ondelete="CASCADE"))
    api_key_id: Mapped[UUID | None] = mapped_column(ForeignKey("api_keys.id", ondelete="CASCADE"))
    tool: Mapped[str]
    reference_type: Mapped[str]
    reference_id: Mapped[UUID]
    credits: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(server_default="reserved")
    charged: Mapped[int | None] = mapped_column(BigInteger)
