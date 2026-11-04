from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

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
)
SCOPES_ARRAY = "ARRAY[" + ", ".join(f"'{scope}'" for scope in INTEGRATION_SCOPES) + "]::text[]"
EMAIL_PATTERN = r"'^[^@\s]+@[^@\s]+\.[^@\s]+$'"
LAUNCH_PERMISSIONS = (
    ("moderation.manage", "Review content reports and disable shared videos, voices or accounts"),
    ("support.read", "Read and resolve contact form messages"),
    ("integrations.manage", "Review, verify and block MCP clients"),
)
FIRST_LAUNCH_PERMISSION_INDEX = 26
INSERT_ADMIN_LAUNCH_PERMISSIONS = (
    "INSERT INTO role_permissions (role_id, permission_id) "
    "SELECT roles.id, permissions.id FROM roles CROSS JOIN permissions "
    "WHERE roles.key = 'admin' AND permissions.key IN ('moderation.manage', 'support.read', 'integrations.manage')"
)
DELETE_LAUNCH_PERMISSIONS = (
    "DELETE FROM permissions WHERE key IN ('moderation.manage', 'support.read', 'integrations.manage')"
)
CREATE_USER_CONSENTS_TRIGGER = (
    "CREATE TRIGGER trg_user_consents_append_only BEFORE UPDATE OR DELETE ON user_consents "
    "FOR EACH ROW EXECUTE FUNCTION forbid_append_only_mutation()"
)
DROP_USER_CONSENTS_TRIGGER = "DROP TRIGGER IF EXISTS trg_user_consents_append_only ON user_consents"
SKILL_VERSION_CHECKS = (
    "ck_skill_versions_public_summary_review_consistent",
    "ck_skill_versions_public_summary_md_length",
)
SKILL_VERSION_COLUMNS = ("public_summary_reviewed_by", "public_summary_reviewed_at", "public_summary_md")
SHARE_LINK_CHECKS = (
    "ck_share_links_blocked_by_consistent",
    "ck_share_links_block_reason_length",
    "ck_share_links_block_consistent",
)
SHARE_LINK_COLUMNS = ("block_reason", "blocked_by", "blocked_at")
EARLIER_ACTOR_TYPES = "actor_type IN ('user', 'admin', 'system', 'api_key')"
LAUNCH_ACTOR_TYPES = "actor_type IN ('user', 'admin', 'system', 'api_key', 'mcp_client')"
IN_FLIGHT_JOB_STATUSES = "status NOT IN ('completed', 'failed', 'cancelled', 'awaiting_approval')"
SWEPT_TARGET_STATUSES = "status IN ('pending', 'uploading', 'publishing', 'unknown')"
PERFORMANCE_INDEXES = (
    ("ix_jobs_user_id_status_created_at_id", "jobs"),
    ("ix_jobs_created_at_id", "jobs"),
    ("ix_jobs_status_created_at_id", "jobs"),
    ("ix_jobs_completed_at", "jobs"),
    ("ix_jobs_in_flight_id", "jobs"),
    ("ix_jobs_awaiting_approval_id", "jobs"),
    ("ix_publication_targets_sweep_updated_at_id", "publication_targets"),
    ("ix_usage_records_created_at", "usage_records"),
    ("ix_publications_user_id_created_at_id", "publications"),
)
REFUSE_DOWNGRADE_WITH_MCP_AUDIT_ENTRIES = """DO $guard$
BEGIN
    IF EXISTS (SELECT 1 FROM audit_log WHERE actor_type = 'mcp_client') THEN
        RAISE EXCEPTION 'audit_log holds mcp_client entries, which are append-only evidence; 0010 cannot be downgraded'
            USING ERRCODE = 'object_in_use';
    END IF;
END
$guard$"""


def timestamps() -> list[sa.Column[datetime]]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def text_array() -> postgresql.ARRAY[str]:
    return postgresql.ARRAY(sa.Text())


def create_api_keys() -> None:
    op.create_table(
        "api_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("prefix", sa.Text(), nullable=False),
        sa.Column("key_hash", sa.LargeBinary(), nullable=False),
        sa.Column("scopes", text_array(), nullable=False),
        sa.Column("daily_credit_limit", sa.BigInteger(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        *timestamps(),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 64", name=op.f("ck_api_keys_name_length")),
        sa.CheckConstraint("prefix ~ '^mtl_[a-z0-9]{8}$'", name=op.f("ck_api_keys_prefix_format")),
        sa.CheckConstraint("octet_length(key_hash) = 32", name=op.f("ck_api_keys_key_hash_length")),
        sa.CheckConstraint("cardinality(scopes) >= 1", name=op.f("ck_api_keys_scopes_not_empty")),
        sa.CheckConstraint(f"scopes <@ {SCOPES_ARRAY}", name=op.f("ck_api_keys_scopes_valid")),
        sa.CheckConstraint(
            "daily_credit_limit IS NULL OR daily_credit_limit >= 0",
            name=op.f("ck_api_keys_daily_credit_limit_non_negative"),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_api_keys_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_api_keys")),
        sa.UniqueConstraint("prefix", name=op.f("uq_api_keys_prefix")),
        sa.UniqueConstraint("key_hash", name=op.f("uq_api_keys_key_hash")),
    )
    op.create_index(op.f("ix_api_keys_user_id_created_at"), "api_keys", ["user_id", "created_at"])
    op.create_index(
        op.f("ix_api_keys_expires_at"),
        "api_keys",
        ["expires_at"],
        postgresql_where=sa.text("expires_at IS NOT NULL"),
    )
    op.create_index(
        op.f("ix_api_keys_revoked_at"),
        "api_keys",
        ["revoked_at"],
        postgresql_where=sa.text("revoked_at IS NOT NULL"),
    )


def create_mcp_clients() -> None:
    op.create_table(
        "mcp_clients",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("registration_type", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("client_uri", sa.Text(), nullable=True),
        sa.Column("logo_uri", sa.Text(), nullable=True),
        sa.Column("redirect_uris", text_array(), nullable=False),
        sa.Column(
            "grant_types",
            text_array(),
            server_default=sa.text("'{authorization_code,refresh_token}'"),
            nullable=False,
        ),
        sa.Column("token_endpoint_auth_method", sa.Text(), server_default="none", nullable=False),
        sa.Column("client_secret_hash", sa.LargeBinary(), nullable=True),
        sa.Column("software_id", sa.Text(), nullable=True),
        sa.Column("software_version", sa.Text(), nullable=True),
        sa.Column(
            "metadata", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("metadata_fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_verified", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("blocked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("blocked_by", sa.Uuid(), nullable=True),
        sa.Column("block_reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("registration_ip", postgresql.INET(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        *timestamps(),
        sa.CheckConstraint("char_length(client_id) BETWEEN 1 AND 2048", name=op.f("ck_mcp_clients_client_id_length")),
        sa.CheckConstraint(
            "registration_type IN ('dynamic', 'metadata_document', 'manual')",
            name=op.f("ck_mcp_clients_registration_type"),
        ),
        sa.CheckConstraint(
            r"registration_type <> 'metadata_document' OR client_id ~ '^https://[^/\s]+/[^#\s]+$'",
            name=op.f("ck_mcp_clients_metadata_document_url"),
        ),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 200", name=op.f("ck_mcp_clients_name_length")),
        sa.CheckConstraint(
            "(client_uri IS NULL OR char_length(client_uri) BETWEEN 1 AND 2048) "
            "AND (logo_uri IS NULL OR char_length(logo_uri) BETWEEN 1 AND 2048)",
            name=op.f("ck_mcp_clients_uri_length"),
        ),
        sa.CheckConstraint(
            "cardinality(redirect_uris) BETWEEN 1 AND 20", name=op.f("ck_mcp_clients_redirect_uris_size")
        ),
        sa.CheckConstraint(
            "cardinality(grant_types) >= 1 AND grant_types <@ ARRAY['authorization_code', 'refresh_token']::text[]",
            name=op.f("ck_mcp_clients_grant_types_valid"),
        ),
        sa.CheckConstraint(
            "token_endpoint_auth_method IN ('none', 'client_secret_post', 'client_secret_basic')",
            name=op.f("ck_mcp_clients_token_endpoint_auth_method"),
        ),
        sa.CheckConstraint(
            "client_secret_hash IS NULL OR octet_length(client_secret_hash) = 32",
            name=op.f("ck_mcp_clients_client_secret_hash_length"),
        ),
        sa.CheckConstraint(
            "(token_endpoint_auth_method = 'none') = (client_secret_hash IS NULL)",
            name=op.f("ck_mcp_clients_secret_matches_type"),
        ),
        sa.CheckConstraint(
            "(software_id IS NULL OR char_length(software_id) BETWEEN 1 AND 255) "
            "AND (software_version IS NULL OR char_length(software_version) BETWEEN 1 AND 64)",
            name=op.f("ck_mcp_clients_software_length"),
        ),
        sa.CheckConstraint("jsonb_typeof(metadata) = 'object'", name=op.f("ck_mcp_clients_metadata_object")),
        sa.CheckConstraint(
            "metadata_expires_at IS NULL "
            "OR (metadata_fetched_at IS NOT NULL AND metadata_expires_at >= metadata_fetched_at)",
            name=op.f("ck_mcp_clients_metadata_cache_consistent"),
        ),
        sa.CheckConstraint(
            "(blocked_at IS NULL) = (block_reason IS NULL) AND (blocked_by IS NULL OR blocked_at IS NOT NULL)",
            name=op.f("ck_mcp_clients_block_consistent"),
        ),
        sa.CheckConstraint(
            "block_reason IS NULL OR char_length(block_reason) BETWEEN 1 AND 500",
            name=op.f("ck_mcp_clients_block_reason_length"),
        ),
        sa.ForeignKeyConstraint(
            ["blocked_by"], ["users.id"], name=op.f("fk_mcp_clients_blocked_by_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_mcp_clients_created_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mcp_clients")),
        sa.UniqueConstraint("client_id", name=op.f("uq_mcp_clients_client_id")),
    )
    op.create_index(op.f("ix_mcp_clients_created_at"), "mcp_clients", ["created_at"])
    op.create_index(op.f("ix_mcp_clients_blocked_by"), "mcp_clients", ["blocked_by"])
    op.create_index(op.f("ix_mcp_clients_created_by"), "mcp_clients", ["created_by"])
    op.create_index(
        op.f("ix_mcp_clients_registration_type_last_used_at"), "mcp_clients", ["registration_type", "last_used_at"]
    )


def create_mcp_grants() -> None:
    op.create_table(
        "mcp_grants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("scopes", text_array(), nullable=False),
        sa.Column("resource", sa.Text(), nullable=False),
        sa.Column("daily_credit_limit", sa.BigInteger(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoke_reason", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *timestamps(),
        sa.CheckConstraint("cardinality(scopes) >= 1", name=op.f("ck_mcp_grants_scopes_not_empty")),
        sa.CheckConstraint(f"scopes <@ {SCOPES_ARRAY}", name=op.f("ck_mcp_grants_scopes_valid")),
        sa.CheckConstraint(
            r"char_length(resource) BETWEEN 1 AND 2048 AND resource ~ '^https?://[^#\s]+$'",
            name=op.f("ck_mcp_grants_resource_format"),
        ),
        sa.CheckConstraint("daily_credit_limit >= 0", name=op.f("ck_mcp_grants_daily_credit_limit_non_negative")),
        sa.CheckConstraint(
            "revoke_reason IS NULL OR revoke_reason IN "
            "('user', 'admin', 'client', 'reuse_detected', 'client_blocked', 'user_suspended', 'user_deleted')",
            name=op.f("ck_mcp_grants_revoke_reason"),
        ),
        sa.CheckConstraint(
            "(revoked_at IS NULL) = (revoke_reason IS NULL)", name=op.f("ck_mcp_grants_revocation_consistent")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_mcp_grants_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["client_id"], ["mcp_clients.id"], name=op.f("fk_mcp_grants_client_id_mcp_clients"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mcp_grants")),
    )
    op.create_index(
        op.f("ix_mcp_grants_user_id_client_id"),
        "mcp_grants",
        ["user_id", "client_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_index(op.f("ix_mcp_grants_user_id_created_at"), "mcp_grants", ["user_id", "created_at"])
    op.create_index(op.f("ix_mcp_grants_client_id"), "mcp_grants", ["client_id"])
    op.create_index(op.f("ix_mcp_grants_expires_at"), "mcp_grants", ["expires_at"])
    op.create_index(
        op.f("ix_mcp_grants_revoked_at"),
        "mcp_grants",
        ["revoked_at"],
        postgresql_where=sa.text("revoked_at IS NOT NULL"),
    )


def create_mcp_refresh_tokens() -> None:
    op.create_table(
        "mcp_refresh_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("grant_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idle_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("absolute_expires_at", sa.DateTime(timezone=True), nullable=False),
        *timestamps(),
        sa.CheckConstraint("octet_length(token_hash) = 32", name=op.f("ck_mcp_refresh_tokens_token_hash_length")),
        sa.CheckConstraint("idle_expires_at <= absolute_expires_at", name=op.f("ck_mcp_refresh_tokens_expiry_order")),
        sa.CheckConstraint("parent_id IS NULL OR parent_id <> id", name=op.f("ck_mcp_refresh_tokens_not_own_parent")),
        sa.ForeignKeyConstraint(
            ["grant_id"], ["mcp_grants.id"], name=op.f("fk_mcp_refresh_tokens_grant_id_mcp_grants"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["mcp_refresh_tokens.id"],
            name=op.f("fk_mcp_refresh_tokens_parent_id_mcp_refresh_tokens"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mcp_refresh_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_mcp_refresh_tokens_token_hash")),
    )
    op.create_index(op.f("ix_mcp_refresh_tokens_grant_id"), "mcp_refresh_tokens", ["grant_id"])
    op.create_index(op.f("ix_mcp_refresh_tokens_parent_id"), "mcp_refresh_tokens", ["parent_id"])
    op.create_index(op.f("ix_mcp_refresh_tokens_absolute_expires_at"), "mcp_refresh_tokens", ["absolute_expires_at"])


def create_integration_usage() -> None:
    op.create_table(
        "integration_usage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("mcp_grant_id", sa.Uuid(), nullable=True),
        sa.Column("api_key_id", sa.Uuid(), nullable=True),
        sa.Column("tool", sa.Text(), nullable=False),
        sa.Column("reference_type", sa.Text(), nullable=False),
        sa.Column("reference_id", sa.Uuid(), nullable=False),
        sa.Column("credits", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), server_default="reserved", nullable=False),
        sa.Column("charged", sa.BigInteger(), nullable=True),
        *timestamps(),
        sa.CheckConstraint("num_nonnulls(mcp_grant_id, api_key_id) = 1", name=op.f("ck_integration_usage_principal")),
        sa.CheckConstraint("tool ~ '^[a-z][a-z0-9_]{0,63}$'", name=op.f("ck_integration_usage_tool_format")),
        sa.CheckConstraint(
            "reference_type IN ('job', 'publication')", name=op.f("ck_integration_usage_reference_type")
        ),
        sa.CheckConstraint("status IN ('reserved', 'committed', 'released')", name=op.f("ck_integration_usage_status")),
        sa.CheckConstraint(
            "credits >= 0 AND (charged IS NULL OR charged BETWEEN 0 AND credits)",
            name=op.f("ck_integration_usage_credits_range"),
        ),
        sa.CheckConstraint(
            "(status = 'committed') = (charged IS NOT NULL)", name=op.f("ck_integration_usage_charged_consistent")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_integration_usage_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["mcp_grant_id"],
            ["mcp_grants.id"],
            name=op.f("fk_integration_usage_mcp_grant_id_mcp_grants"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["api_key_id"], ["api_keys.id"], name=op.f("fk_integration_usage_api_key_id_api_keys"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integration_usage")),
        sa.UniqueConstraint(
            "reference_type", "reference_id", name=op.f("uq_integration_usage_reference_type_reference_id")
        ),
    )
    op.create_index(
        op.f("ix_integration_usage_mcp_grant_id_created_at"), "integration_usage", ["mcp_grant_id", "created_at"]
    )
    op.create_index(
        op.f("ix_integration_usage_api_key_id_created_at"), "integration_usage", ["api_key_id", "created_at"]
    )
    op.create_index(op.f("ix_integration_usage_user_id"), "integration_usage", ["user_id"])
    op.create_index(op.f("ix_integration_usage_created_at"), "integration_usage", ["created_at"])


def create_content_reports() -> None:
    op.create_table(
        "content_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("subject_type", sa.Text(), nullable=False),
        sa.Column("share_link_id", sa.Uuid(), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("voice_id", sa.Uuid(), nullable=True),
        sa.Column("subject_user_id", sa.Uuid(), nullable=False),
        sa.Column("reporter_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("reporter_email", postgresql.CITEXT(), nullable=True),
        sa.Column("reporter_ip", postgresql.INET(), nullable=True),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column("action", sa.Text(), nullable=True),
        sa.Column("handled_by", sa.Uuid(), nullable=True),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution", sa.Text(), nullable=True),
        *timestamps(),
        sa.CheckConstraint(
            "subject_type IN ('share_link', 'voice', 'account')", name=op.f("ck_content_reports_subject_type")
        ),
        sa.CheckConstraint(
            "(subject_type <> 'share_link' OR voice_id IS NULL) "
            "AND (subject_type <> 'voice' OR (share_link_id IS NULL AND job_id IS NULL)) "
            "AND (subject_type <> 'account' OR (share_link_id IS NULL AND voice_id IS NULL))",
            name=op.f("ck_content_reports_subject_columns"),
        ),
        sa.CheckConstraint("source IN ('user', 'system')", name=op.f("ck_content_reports_source")),
        sa.CheckConstraint(
            "reason IN ('sexual_content', 'violence', 'hate_or_harassment', 'misinformation', 'copyright', "
            "'privacy', 'spam_or_scam', 'voice_misuse', 'job_velocity', 'other')",
            name=op.f("ck_content_reports_reason"),
        ),
        sa.CheckConstraint(
            "(source = 'system') = (reason = 'job_velocity') AND (source = 'user' OR (subject_type = 'account' "
            "AND reporter_id IS NULL AND reporter_email IS NULL AND reporter_ip IS NULL))",
            name=op.f("ck_content_reports_source_consistent"),
        ),
        sa.CheckConstraint(
            "details IS NULL OR char_length(details) BETWEEN 1 AND 2000", name=op.f("ck_content_reports_details_length")
        ),
        sa.CheckConstraint(
            f"reporter_email IS NULL OR (reporter_email ~ {EMAIL_PATTERN} AND char_length(reporter_email) <= 320)",
            name=op.f("ck_content_reports_reporter_email_format"),
        ),
        sa.CheckConstraint("status IN ('open', 'actioned', 'dismissed')", name=op.f("ck_content_reports_status")),
        sa.CheckConstraint(
            "action IS NULL OR action IN ('share_link_disabled', 'owner_suspended', 'voice_disabled', "
            "'limits_applied')",
            name=op.f("ck_content_reports_action"),
        ),
        sa.CheckConstraint(
            "(status = 'actioned') = (action IS NOT NULL)", name=op.f("ck_content_reports_action_consistent")
        ),
        sa.CheckConstraint(
            "(status = 'open') = (handled_at IS NULL) AND (handled_by IS NULL OR handled_at IS NOT NULL)",
            name=op.f("ck_content_reports_handled_consistent"),
        ),
        sa.CheckConstraint(
            "resolution IS NULL OR char_length(resolution) BETWEEN 1 AND 2000",
            name=op.f("ck_content_reports_resolution_length"),
        ),
        sa.ForeignKeyConstraint(
            ["share_link_id"],
            ["share_links.id"],
            name=op.f("fk_content_reports_share_link_id_share_links"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_content_reports_job_id_jobs"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["voice_id"], ["voices.id"], name=op.f("fk_content_reports_voice_id_voices"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["subject_user_id"],
            ["users.id"],
            name=op.f("fk_content_reports_subject_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reporter_id"], ["users.id"], name=op.f("fk_content_reports_reporter_id_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["handled_by"], ["users.id"], name=op.f("fk_content_reports_handled_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_content_reports")),
    )
    op.create_index(op.f("ix_content_reports_status_created_at"), "content_reports", ["status", "created_at"])
    op.create_index(
        op.f("ix_content_reports_subject_user_id_created_at"), "content_reports", ["subject_user_id", "created_at"]
    )
    for column in ("share_link_id", "job_id", "voice_id", "reporter_id", "handled_by"):
        op.create_index(op.f(f"ix_content_reports_{column}"), "content_reports", [column])
    op.create_index(
        op.f("ix_content_reports_handled_at"),
        "content_reports",
        ["handled_at"],
        postgresql_where=sa.text("handled_at IS NOT NULL"),
    )


def create_email_suppressions() -> None:
    op.create_table(
        "email_suppressions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("source_event", sa.Text(), nullable=True),
        sa.Column(
            "details", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        *timestamps(),
        sa.CheckConstraint(
            f"email ~ {EMAIL_PATTERN} AND char_length(email) <= 320", name=op.f("ck_email_suppressions_email_format")
        ),
        sa.CheckConstraint("reason IN ('bounce', 'complaint', 'manual')", name=op.f("ck_email_suppressions_reason")),
        sa.CheckConstraint(
            "source_event IS NULL OR char_length(source_event) BETWEEN 1 AND 255",
            name=op.f("ck_email_suppressions_source_event_length"),
        ),
        sa.CheckConstraint("jsonb_typeof(details) = 'object'", name=op.f("ck_email_suppressions_details_object")),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_email_suppressions_created_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_suppressions")),
        sa.UniqueConstraint("email", name=op.f("uq_email_suppressions_email")),
    )
    op.create_index(op.f("ix_email_suppressions_created_at"), "email_suppressions", ["created_at"])
    op.create_index(op.f("ix_email_suppressions_created_by"), "email_suppressions", ["created_by"])


def create_contact_messages() -> None:
    op.create_table(
        "contact_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="new", nullable=False),
        sa.Column("handled_by", sa.Uuid(), nullable=True),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        *timestamps(),
        sa.CheckConstraint("status IN ('new', 'handled', 'spam')", name=op.f("ck_contact_messages_status")),
        sa.CheckConstraint(
            "(status = 'new') = (handled_at IS NULL) AND (handled_by IS NULL OR handled_at IS NOT NULL)",
            name=op.f("ck_contact_messages_handled_consistent"),
        ),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 120", name=op.f("ck_contact_messages_name_length")),
        sa.CheckConstraint(
            f"email ~ {EMAIL_PATTERN} AND char_length(email) <= 320", name=op.f("ck_contact_messages_email_format")
        ),
        sa.CheckConstraint("char_length(subject) BETWEEN 1 AND 200", name=op.f("ck_contact_messages_subject_length")),
        sa.CheckConstraint("char_length(body) BETWEEN 1 AND 5000", name=op.f("ck_contact_messages_body_length")),
        sa.CheckConstraint(
            "user_agent IS NULL OR char_length(user_agent) <= 512", name=op.f("ck_contact_messages_user_agent_length")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_contact_messages_user_id_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["handled_by"], ["users.id"], name=op.f("fk_contact_messages_handled_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contact_messages")),
    )
    op.create_index(op.f("ix_contact_messages_status_created_at"), "contact_messages", ["status", "created_at"])
    op.create_index(op.f("ix_contact_messages_created_at"), "contact_messages", ["created_at"])
    op.create_index(op.f("ix_contact_messages_user_id"), "contact_messages", ["user_id"])
    op.create_index(op.f("ix_contact_messages_handled_by"), "contact_messages", ["handled_by"])


def create_user_consents() -> None:
    op.create_table(
        "user_consents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("document", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("context", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("document IN ('terms', 'privacy')", name=op.f("ck_user_consents_document")),
        sa.CheckConstraint(
            "version ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$'", name=op.f("ck_user_consents_version_format")
        ),
        sa.CheckConstraint(
            "context IN ('registration', 'oauth_registration', 'reacceptance')", name=op.f("ck_user_consents_context")
        ),
        sa.CheckConstraint(
            "user_agent IS NULL OR char_length(user_agent) <= 512", name=op.f("ck_user_consents_user_agent_length")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_user_consents_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_consents")),
    )
    op.create_index(
        op.f("ix_user_consents_user_id_document_accepted_at"), "user_consents", ["user_id", "document", "accepted_at"]
    )
    op.execute(CREATE_USER_CONSENTS_TRIGGER)


def expand_skill_versions() -> None:
    op.add_column("skill_versions", sa.Column("public_summary_md", sa.Text(), nullable=True))
    op.add_column("skill_versions", sa.Column("public_summary_reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("skill_versions", sa.Column("public_summary_reviewed_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_skill_versions_public_summary_reviewed_by_users"),
        "skill_versions",
        "users",
        ["public_summary_reviewed_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_skill_versions_public_summary_reviewed_by"), "skill_versions", ["public_summary_reviewed_by"]
    )
    op.create_check_constraint(
        op.f("ck_skill_versions_public_summary_md_length"),
        "skill_versions",
        "public_summary_md IS NULL OR char_length(public_summary_md) BETWEEN 1 AND 4000",
    )
    op.create_check_constraint(
        op.f("ck_skill_versions_public_summary_review_consistent"),
        "skill_versions",
        "(public_summary_reviewed_at IS NULL OR public_summary_md IS NOT NULL) "
        "AND (public_summary_reviewed_by IS NULL OR public_summary_reviewed_at IS NOT NULL)",
    )


def contract_skill_versions() -> None:
    for name in SKILL_VERSION_CHECKS:
        op.drop_constraint(op.f(name), "skill_versions", type_="check")
    op.drop_index(op.f("ix_skill_versions_public_summary_reviewed_by"), table_name="skill_versions")
    op.drop_constraint(op.f("fk_skill_versions_public_summary_reviewed_by_users"), "skill_versions", type_="foreignkey")
    for column in SKILL_VERSION_COLUMNS:
        op.drop_column("skill_versions", column)


def expand_share_links() -> None:
    op.add_column("share_links", sa.Column("blocked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("share_links", sa.Column("blocked_by", sa.Uuid(), nullable=True))
    op.add_column("share_links", sa.Column("block_reason", sa.Text(), nullable=True))
    op.create_foreign_key(
        op.f("fk_share_links_blocked_by_users"), "share_links", "users", ["blocked_by"], ["id"], ondelete="SET NULL"
    )
    op.create_index(op.f("ix_share_links_blocked_by"), "share_links", ["blocked_by"])
    op.create_check_constraint(
        op.f("ck_share_links_block_consistent"), "share_links", "(blocked_at IS NULL) = (block_reason IS NULL)"
    )
    op.create_check_constraint(
        op.f("ck_share_links_block_reason_length"),
        "share_links",
        "block_reason IS NULL OR char_length(block_reason) BETWEEN 1 AND 500",
    )
    op.create_check_constraint(
        op.f("ck_share_links_blocked_by_consistent"), "share_links", "blocked_by IS NULL OR blocked_at IS NOT NULL"
    )


def contract_share_links() -> None:
    for name in SHARE_LINK_CHECKS:
        op.drop_constraint(op.f(name), "share_links", type_="check")
    op.drop_index(op.f("ix_share_links_blocked_by"), table_name="share_links")
    op.drop_constraint(op.f("fk_share_links_blocked_by_users"), "share_links", type_="foreignkey")
    for column in SHARE_LINK_COLUMNS:
        op.drop_column("share_links", column)


def widen_audit_actor_types() -> None:
    op.drop_constraint(op.f("ck_audit_log_actor_type"), "audit_log", type_="check")
    op.create_check_constraint(op.f("ck_audit_log_actor_type"), "audit_log", LAUNCH_ACTOR_TYPES)


def narrow_audit_actor_types() -> None:
    op.drop_constraint(op.f("ck_audit_log_actor_type"), "audit_log", type_="check")
    op.create_check_constraint(op.f("ck_audit_log_actor_type"), "audit_log", EARLIER_ACTOR_TYPES)


def create_performance_indexes() -> None:
    op.create_index(op.f("ix_jobs_user_id_status_created_at_id"), "jobs", ["user_id", "status", "created_at", "id"])
    op.create_index(op.f("ix_jobs_created_at_id"), "jobs", ["created_at", "id"])
    op.create_index(op.f("ix_jobs_status_created_at_id"), "jobs", ["status", "created_at", "id"])
    op.create_index(
        op.f("ix_jobs_completed_at"), "jobs", ["completed_at"], postgresql_where=sa.text("completed_at IS NOT NULL")
    )
    op.create_index(op.f("ix_jobs_in_flight_id"), "jobs", ["id"], postgresql_where=sa.text(IN_FLIGHT_JOB_STATUSES))
    op.create_index(
        op.f("ix_jobs_awaiting_approval_id"), "jobs", ["id"], postgresql_where=sa.text("status = 'awaiting_approval'")
    )
    op.create_index(
        op.f("ix_publication_targets_sweep_updated_at_id"),
        "publication_targets",
        ["updated_at", "id"],
        postgresql_where=sa.text(SWEPT_TARGET_STATUSES),
    )
    op.create_index(
        op.f("ix_usage_records_created_at"), "usage_records", ["created_at"], postgresql_include=["cost_micros_usd"]
    )
    op.create_index(op.f("ix_publications_user_id_created_at_id"), "publications", ["user_id", "created_at", "id"])


def drop_performance_indexes() -> None:
    for name, table in reversed(PERFORMANCE_INDEXES):
        op.drop_index(op.f(name), table_name=table)


def seed_permissions() -> None:
    permission_table = sa.table(
        "permissions",
        sa.column("id", sa.Uuid()),
        sa.column("key", sa.Text()),
        sa.column("description", sa.Text()),
    )
    op.bulk_insert(
        permission_table,
        [
            {
                "id": UUID(f"0199eb00-0000-7000-8000-{index:012d}"),
                "key": key,
                "description": description,
            }
            for index, (key, description) in enumerate(LAUNCH_PERMISSIONS, start=FIRST_LAUNCH_PERMISSION_INDEX)
        ],
    )
    op.execute(INSERT_ADMIN_LAUNCH_PERMISSIONS)


def upgrade() -> None:
    create_api_keys()
    create_mcp_clients()
    create_mcp_grants()
    create_mcp_refresh_tokens()
    create_integration_usage()
    create_content_reports()
    create_email_suppressions()
    create_contact_messages()
    create_user_consents()
    expand_skill_versions()
    expand_share_links()
    widen_audit_actor_types()
    create_performance_indexes()
    seed_permissions()


def downgrade() -> None:
    op.execute(REFUSE_DOWNGRADE_WITH_MCP_AUDIT_ENTRIES)
    op.execute(DELETE_LAUNCH_PERMISSIONS)
    drop_performance_indexes()
    narrow_audit_actor_types()
    contract_share_links()
    contract_skill_versions()
    op.execute(DROP_USER_CONSENTS_TRIGGER)
    op.drop_table("user_consents")
    op.drop_table("contact_messages")
    op.drop_table("email_suppressions")
    op.drop_table("content_reports")
    op.drop_table("integration_usage")
    op.drop_table("mcp_refresh_tokens")
    op.drop_table("mcp_grants")
    op.drop_table("mcp_clients")
    op.drop_table("api_keys")
