from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

ASPECTS = "ARRAY['16:9', '9:16', '1:1']::text[]"
ERROR_CLASSES = "('auth', 'rate_limited', 'validation', 'transient', 'rejected')"
PUBLISHING_PERMISSIONS = (
    ("publishing.read_all", "Read the publications and platform connections of every user"),
    ("publishing.specs.manage", "Edit the platform specifications that limit publishing"),
)
FIRST_PUBLISHING_PERMISSION_INDEX = 24
INSERT_ADMIN_PUBLISHING_PERMISSIONS = (
    "INSERT INTO role_permissions (role_id, permission_id) "
    "SELECT roles.id, permissions.id FROM roles CROSS JOIN permissions "
    "WHERE roles.key = 'admin' AND permissions.key = 'publishing.read_all'"
)
DELETE_PUBLISHING_PERMISSIONS = (
    "DELETE FROM permissions WHERE key IN ('publishing.read_all', 'publishing.specs.manage')"
)


def timestamps() -> list[sa.Column[datetime]]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def text_array() -> postgresql.ARRAY[str]:
    return postgresql.ARRAY(sa.Text())


def create_platform_specs() -> None:
    op.create_table(
        "platform_specs",
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("content_kind", sa.Text(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("aspects", text_array(), nullable=False),
        sa.Column("min_duration_ms", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_duration_ms", sa.Integer(), nullable=False),
        sa.Column("max_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("caption_max_chars", sa.Integer(), nullable=False),
        sa.Column("title_max_chars", sa.Integer(), nullable=True),
        sa.Column("hashtag_max", sa.Integer(), nullable=True),
        sa.Column("counting_method", sa.Text(), server_default="characters", nullable=False),
        sa.Column("rate_limit_per_hour", sa.Integer(), nullable=False),
        sa.Column("rate_limit_per_day", sa.Integer(), nullable=True),
        sa.Column("account_limit_per_day", sa.Integer(), nullable=True),
        sa.Column("required_settings", text_array(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("api_version", sa.Text(), nullable=True),
        sa.Column("seed_revision", sa.Integer(), server_default="0", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "metadata", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        *timestamps(),
        sa.CheckConstraint("platform ~ '^[a-z][a-z0-9_]{0,39}$'", name=op.f("ck_platform_specs_platform_format")),
        sa.CheckConstraint("char_length(display_name) BETWEEN 1 AND 80", name=op.f("ck_platform_specs_display_name")),
        sa.CheckConstraint("kind IN ('oauth', 'api_key')", name=op.f("ck_platform_specs_kind")),
        sa.CheckConstraint("content_kind IN ('video', 'article')", name=op.f("ck_platform_specs_content_kind")),
        sa.CheckConstraint(
            f"aspects <@ {ASPECTS} AND cardinality(aspects) >= 1", name=op.f("ck_platform_specs_aspects_valid")
        ),
        sa.CheckConstraint(
            "max_duration_ms > 0 AND max_size_bytes > 0 AND caption_max_chars > 0 AND rate_limit_per_hour > 0",
            name=op.f("ck_platform_specs_limits_positive"),
        ),
        sa.CheckConstraint(
            "min_duration_ms >= 0 AND min_duration_ms <= max_duration_ms",
            name=op.f("ck_platform_specs_duration_range"),
        ),
        sa.CheckConstraint(
            "(title_max_chars IS NULL OR title_max_chars > 0) AND (hashtag_max IS NULL OR hashtag_max >= 0) "
            "AND (rate_limit_per_day IS NULL OR rate_limit_per_day > 0) "
            "AND (account_limit_per_day IS NULL OR account_limit_per_day > 0)",
            name=op.f("ck_platform_specs_optional_limits"),
        ),
        sa.CheckConstraint(
            "counting_method IN ('characters', 'utf16', 'graphemes', 'bytes', 'x_weighted')",
            name=op.f("ck_platform_specs_counting_method"),
        ),
        sa.CheckConstraint(
            "cardinality(required_settings) <= 20", name=op.f("ck_platform_specs_required_settings_size")
        ),
        sa.CheckConstraint(
            "api_version IS NULL OR char_length(api_version) BETWEEN 1 AND 40",
            name=op.f("ck_platform_specs_api_version_length"),
        ),
        sa.CheckConstraint("seed_revision >= 0 AND version >= 1", name=op.f("ck_platform_specs_revisions")),
        sa.CheckConstraint("jsonb_typeof(metadata) = 'object'", name=op.f("ck_platform_specs_metadata_object")),
        sa.PrimaryKeyConstraint("platform", name=op.f("pk_platform_specs")),
    )


def create_connected_accounts() -> None:
    op.create_table(
        "connected_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("external_account_id", sa.Text(), nullable=False),
        sa.Column("provider_user_id", sa.Text(), nullable=True),
        sa.Column("account_type", sa.Text(), nullable=True),
        sa.Column("handle", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("avatar_url", sa.Text(), nullable=True),
        sa.Column("scopes", text_array(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("refresh_failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("disconnected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "metadata", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        *timestamps(),
        sa.CheckConstraint(
            "status IN ('active', 'expired', 'revoked', 'error', 'disconnected')",
            name=op.f("ck_connected_accounts_status"),
        ),
        sa.CheckConstraint(
            "char_length(external_account_id) BETWEEN 1 AND 255", name=op.f("ck_connected_accounts_external_id_length")
        ),
        sa.CheckConstraint(
            "provider_user_id IS NULL OR char_length(provider_user_id) BETWEEN 1 AND 255",
            name=op.f("ck_connected_accounts_provider_user_id_length"),
        ),
        sa.CheckConstraint(
            "account_type IS NULL OR account_type ~ '^[a-z][a-z0-9_]{1,39}$'",
            name=op.f("ck_connected_accounts_account_type_format"),
        ),
        sa.CheckConstraint(
            "(handle IS NULL OR char_length(handle) <= 255) "
            "AND (display_name IS NULL OR char_length(display_name) <= 255) "
            "AND (avatar_url IS NULL OR char_length(avatar_url) <= 2048)",
            name=op.f("ck_connected_accounts_profile_length"),
        ),
        sa.CheckConstraint("cardinality(scopes) <= 50", name=op.f("ck_connected_accounts_scopes_size")),
        sa.CheckConstraint(
            "last_error IS NULL OR char_length(last_error) <= 500", name=op.f("ck_connected_accounts_last_error_length")
        ),
        sa.CheckConstraint("refresh_failures >= 0", name=op.f("ck_connected_accounts_refresh_failures")),
        sa.CheckConstraint(
            "(status = 'disconnected') = (disconnected_at IS NOT NULL)",
            name=op.f("ck_connected_accounts_disconnected_consistent"),
        ),
        sa.CheckConstraint("jsonb_typeof(metadata) = 'object'", name=op.f("ck_connected_accounts_metadata_object")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_connected_accounts_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["platform"],
            ["platform_specs.platform"],
            name=op.f("fk_connected_accounts_platform_platform_specs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_connected_accounts")),
        sa.UniqueConstraint(
            "user_id",
            "platform",
            "external_account_id",
            name=op.f("uq_connected_accounts_user_id_platform_external_account_id"),
        ),
    )
    op.create_index(op.f("ix_connected_accounts_platform"), "connected_accounts", ["platform"])
    op.create_index(
        op.f("ix_connected_accounts_platform_provider_user_id"),
        "connected_accounts",
        ["platform", "provider_user_id"],
        postgresql_where=sa.text("provider_user_id IS NOT NULL"),
    )
    op.create_index(
        op.f("ix_connected_accounts_status_token_expires_at"),
        "connected_accounts",
        ["status", "token_expires_at"],
        postgresql_where=sa.text("status = 'active'"),
    )


def create_account_credentials() -> None:
    op.create_table(
        "account_credentials",
        sa.Column("connected_account_id", sa.Uuid(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        *timestamps(),
        sa.CheckConstraint("octet_length(nonce) = 12", name=op.f("ck_account_credentials_nonce_length")),
        sa.CheckConstraint("octet_length(ciphertext) > 16", name=op.f("ck_account_credentials_ciphertext_length")),
        sa.CheckConstraint("key_version >= 1", name=op.f("ck_account_credentials_key_version_positive")),
        sa.ForeignKeyConstraint(
            ["connected_account_id"],
            ["connected_accounts.id"],
            name=op.f("fk_account_credentials_connected_account_id_connected_accounts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("connected_account_id", name=op.f("pk_account_credentials")),
    )
    op.create_index(op.f("ix_account_credentials_key_version"), "account_credentials", ["key_version"])


def create_publications() -> None:
    op.create_table(
        "publications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("master_caption", sa.Text(), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timezone", sa.Text(), server_default="UTC", nullable=False),
        sa.Column("status", sa.Text(), server_default="draft", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        *timestamps(),
        sa.CheckConstraint(
            "status IN ('draft', 'scheduled', 'publishing', 'completed', 'partially_failed', 'failed', 'cancelled')",
            name=op.f("ck_publications_status"),
        ),
        sa.CheckConstraint(
            "status <> 'scheduled' OR scheduled_at IS NOT NULL", name=op.f("ck_publications_scheduled_has_time")
        ),
        sa.CheckConstraint(
            "master_caption IS NULL OR char_length(master_caption) <= 5000",
            name=op.f("ck_publications_master_caption_length"),
        ),
        sa.CheckConstraint("char_length(timezone) BETWEEN 1 AND 64", name=op.f("ck_publications_timezone_length")),
        sa.CheckConstraint(
            "(completed_at IS NOT NULL) = (status IN ('completed', 'partially_failed', 'failed'))",
            name=op.f("ck_publications_completed_consistent"),
        ),
        sa.CheckConstraint(
            "(cancelled_at IS NOT NULL) = (status = 'cancelled')", name=op.f("ck_publications_cancelled_consistent")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_publications_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name=op.f("fk_publications_job_id_jobs"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publications")),
    )
    op.create_index(op.f("ix_publications_user_id_created_at"), "publications", ["user_id", "created_at"])
    op.create_index(op.f("ix_publications_job_id"), "publications", ["job_id"])
    op.create_index(op.f("ix_publications_status_created_at"), "publications", ["status", "created_at"])
    op.create_index(
        op.f("ix_publications_scheduled_at"),
        "publications",
        ["scheduled_at"],
        postgresql_where=sa.text("status = 'scheduled'"),
    )


def create_publication_targets() -> None:
    op.create_table(
        "publication_targets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("publication_id", sa.Uuid(), nullable=False),
        sa.Column("connected_account_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("aspect", sa.Text(), nullable=False),
        sa.Column("rendition_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("hashtags", text_array(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "settings", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("article", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("depends_on", postgresql.ARRAY(sa.Uuid()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "state", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("external_post_id", sa.Text(), nullable=True),
        sa.Column("external_url", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_error_code", sa.Text(), nullable=True),
        sa.Column("error_class", sa.Text(), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unknown_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reconcile_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("resolution", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("credits_reserved", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("credits_charged", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("reservation_id", sa.Uuid(), nullable=True),
        *timestamps(),
        sa.CheckConstraint(
            "status IN ('pending', 'uploading', 'publishing', 'published', 'unknown', 'failed', 'cancelled')",
            name=op.f("ck_publication_targets_status"),
        ),
        sa.CheckConstraint(
            "(status = 'published') = (published_at IS NOT NULL)",
            name=op.f("ck_publication_targets_published_consistent"),
        ),
        sa.CheckConstraint(
            "attempts >= 0 AND reconcile_attempts >= 0", name=op.f("ck_publication_targets_attempts_non_negative")
        ),
        sa.CheckConstraint("jsonb_typeof(settings) = 'object'", name=op.f("ck_publication_targets_settings_object")),
        sa.CheckConstraint("jsonb_typeof(state) = 'object'", name=op.f("ck_publication_targets_state_object")),
        sa.CheckConstraint(
            "article IS NULL OR jsonb_typeof(article) = 'object'", name=op.f("ck_publication_targets_article_object")
        ),
        sa.CheckConstraint("aspect IN ('16:9', '9:16', '1:1')", name=op.f("ck_publication_targets_aspect")),
        sa.CheckConstraint(
            f"error_class IS NULL OR error_class IN {ERROR_CLASSES}", name=op.f("ck_publication_targets_error_class")
        ),
        sa.CheckConstraint(
            "resolution IS NULL OR resolution IN ('fetch_status', 'user_marked_published', 'user_retried')",
            name=op.f("ck_publication_targets_resolution"),
        ),
        sa.CheckConstraint(
            "(title IS NULL OR char_length(title) <= 300) AND (caption IS NULL OR char_length(caption) <= 20000)",
            name=op.f("ck_publication_targets_text_length"),
        ),
        sa.CheckConstraint(
            "(external_post_id IS NULL OR char_length(external_post_id) <= 255) "
            "AND (external_url IS NULL OR char_length(external_url) <= 2048)",
            name=op.f("ck_publication_targets_external_length"),
        ),
        sa.CheckConstraint(
            "last_error IS NULL OR char_length(last_error) <= 2000",
            name=op.f("ck_publication_targets_last_error_length"),
        ),
        sa.CheckConstraint(
            "last_error_code IS NULL OR last_error_code ~ '^[a-z][a-z0-9_]{1,59}$'",
            name=op.f("ck_publication_targets_last_error_code_format"),
        ),
        sa.CheckConstraint("cardinality(hashtags) <= 100", name=op.f("ck_publication_targets_hashtags_size")),
        sa.CheckConstraint("cardinality(depends_on) <= 12", name=op.f("ck_publication_targets_depends_on_size")),
        sa.CheckConstraint("NOT (id = ANY(depends_on))", name=op.f("ck_publication_targets_depends_not_self")),
        sa.CheckConstraint(
            "credits_reserved >= 0 AND credits_charged >= 0 AND credits_charged <= credits_reserved",
            name=op.f("ck_publication_targets_credits_range"),
        ),
        sa.CheckConstraint(
            "status <> 'unknown' OR unknown_since IS NOT NULL", name=op.f("ck_publication_targets_unknown_has_time")
        ),
        sa.ForeignKeyConstraint(
            ["publication_id"],
            ["publications.id"],
            name=op.f("fk_publication_targets_publication_id_publications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["connected_account_id"],
            ["connected_accounts.id"],
            name=op.f("fk_publication_targets_connected_account_id_connected_accounts"),
            ondelete="NO ACTION",
            deferrable=True,
            initially="DEFERRED",
        ),
        sa.ForeignKeyConstraint(
            ["platform"],
            ["platform_specs.platform"],
            name=op.f("fk_publication_targets_platform_platform_specs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["rendition_id"],
            ["renditions.id"],
            name=op.f("fk_publication_targets_rendition_id_renditions"),
            ondelete="NO ACTION",
            deferrable=True,
            initially="DEFERRED",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publication_targets")),
        sa.UniqueConstraint(
            "publication_id",
            "connected_account_id",
            name=op.f("uq_publication_targets_publication_id_connected_account_id"),
        ),
    )
    op.create_index(
        op.f("ix_publication_targets_connected_account_id"), "publication_targets", ["connected_account_id"]
    )
    op.create_index(op.f("ix_publication_targets_platform"), "publication_targets", ["platform"])
    op.create_index(op.f("ix_publication_targets_rendition_id"), "publication_targets", ["rendition_id"])
    op.create_index(
        op.f("ix_publication_targets_status_last_attempt_at"),
        "publication_targets",
        ["status", "last_attempt_at"],
        postgresql_where=sa.text("status IN ('uploading', 'publishing', 'unknown')"),
    )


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
            for index, (key, description) in enumerate(PUBLISHING_PERMISSIONS, start=FIRST_PUBLISHING_PERMISSION_INDEX)
        ],
    )
    op.execute(INSERT_ADMIN_PUBLISHING_PERMISSIONS)


def upgrade() -> None:
    create_platform_specs()
    create_connected_accounts()
    create_account_credentials()
    create_publications()
    create_publication_targets()
    op.create_foreign_key(
        op.f("fk_usage_records_publication_id_publications"),
        "usage_records",
        "publications",
        ["publication_id"],
        ["id"],
        ondelete="SET NULL",
    )
    seed_permissions()


def downgrade() -> None:
    op.execute(DELETE_PUBLISHING_PERMISSIONS)
    op.drop_constraint(op.f("fk_usage_records_publication_id_publications"), "usage_records", type_="foreignkey")
    op.drop_table("publication_targets")
    op.drop_table("publications")
    op.drop_table("account_credentials")
    op.drop_table("connected_accounts")
    op.drop_table("platform_specs")
