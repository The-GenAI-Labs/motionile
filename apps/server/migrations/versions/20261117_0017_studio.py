from datetime import datetime
from typing import Final

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

EARLIER_SCOPES: Final = (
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
STUDIO_SCOPES: Final = ("studio:read", "studio:write")
EARLIER_REFERENCE_TYPES: Final = "reference_type IN ('job', 'publication', 'publication_target')"
STUDIO_REFERENCE_TYPES: Final = "reference_type IN ('job', 'publication', 'publication_target', 'studio_export')"
ASPECTS: Final = "aspect IN ('16:9', '9:16', '1:1')"
EARLIER_USAGE_COUNTERS: Final = (
    "input_tokens >= 0 AND output_tokens >= 0 AND audio_characters >= 0 AND render_ms >= 0 "
    "AND cost_micros_usd >= 0 AND credits >= 0"
)
USAGE_COUNTERS_WITH_AUDIO: Final = (
    "input_tokens >= 0 AND output_tokens >= 0 AND audio_characters >= 0 AND render_ms >= 0 "
    "AND audio_ms >= 0 AND cost_micros_usd >= 0 AND credits >= 0"
)
ERROR_CODE_FORMAT: Final = "error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]{1,59}$'"
REVISIONS_APPEND_ONLY: Final = """
CREATE TRIGGER trg_studio_revisions_append_only
BEFORE UPDATE OR DELETE ON studio_revisions
FOR EACH ROW EXECUTE FUNCTION forbid_append_only_mutation()
"""
REFUSE_DOWNGRADE_WITH_STUDIO_VALUES: Final = """DO $guard$
BEGIN
    IF EXISTS (SELECT 1 FROM api_keys WHERE scopes && ARRAY['studio:read', 'studio:write']::text[])
        OR EXISTS (SELECT 1 FROM mcp_grants WHERE scopes && ARRAY['studio:read', 'studio:write']::text[])
        OR EXISTS (SELECT 1 FROM mcp_clients WHERE allowed_scopes && ARRAY['studio:read', 'studio:write']::text[]) THEN
        RAISE EXCEPTION 'API keys, MCP grants or clients hold studio scopes; remove them before downgrading 0017'
            USING ERRCODE = 'object_in_use';
    END IF;
    IF EXISTS (SELECT 1 FROM integration_usage WHERE reference_type = 'studio_export') THEN
        RAISE EXCEPTION 'integration_usage holds studio_export rows; 0017 cannot be downgraded'
            USING ERRCODE = 'object_in_use';
    END IF;
END
$guard$"""


def scopes_array(scopes: tuple[str, ...]) -> str:
    return "ARRAY[" + ", ".join(f"'{scope}'" for scope in scopes) + "]::text[]"


def scope_rules(scopes: tuple[str, ...]) -> dict[tuple[str, str], str]:
    array = scopes_array(scopes)
    return {
        ("api_keys", "ck_api_keys_scopes_valid"): f"scopes <@ {array}",
        ("mcp_grants", "ck_mcp_grants_scopes_valid"): f"scopes <@ {array}",
        ("mcp_clients", "ck_mcp_clients_allowed_scopes_valid"): (
            f"allowed_scopes IS NULL OR (cardinality(allowed_scopes) >= 1 AND allowed_scopes <@ {array})"
        ),
    }


def replace_check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, condition)


def timestamps() -> list[sa.Column[datetime]]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def jsonb(name: str, *, default: str | None = None) -> sa.Column[object]:
    return sa.Column(
        name,
        postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text(default) if default is not None else None,
        nullable=False,
    )


def create_projects() -> None:
    op.create_table(
        "studio_projects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("aspect", sa.Text(), nullable=False),
        sa.Column("fps", sa.SmallInteger(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), server_default="0", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        jsonb("document"),
        jsonb("history", default="'{}'::jsonb"),
        *timestamps(),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 120", name=op.f("ck_studio_projects_name_length")),
        sa.CheckConstraint(ASPECTS, name=op.f("ck_studio_projects_aspect")),
        sa.CheckConstraint("fps IN (24, 25, 30, 60)", name=op.f("ck_studio_projects_fps")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_studio_projects_version_positive")),
        sa.CheckConstraint("duration_ms BETWEEN 0 AND 1800000", name=op.f("ck_studio_projects_duration_range")),
        sa.CheckConstraint("jsonb_typeof(document) = 'object'", name=op.f("ck_studio_projects_document_object")),
        sa.CheckConstraint("jsonb_typeof(history) = 'object'", name=op.f("ck_studio_projects_history_object")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_studio_projects_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_studio_projects")),
    )
    op.create_index(
        "ix_studio_projects_user_id_created_at_id", "studio_projects", ["user_id", "created_at", "id"], unique=False
    )


def create_revisions() -> None:
    op.create_table(
        "studio_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("target_number", sa.Integer(), nullable=True),
        sa.Column("summary", sa.Text(), server_default="", nullable=False),
        sa.Column("op_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("has_snapshot", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        jsonb("payload"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("number >= 1", name=op.f("ck_studio_revisions_number_positive")),
        sa.CheckConstraint("author IN ('user', 'agent')", name=op.f("ck_studio_revisions_author")),
        sa.CheckConstraint(
            "kind IN ('create', 'edit', 'undo', 'redo', 'restore')", name=op.f("ck_studio_revisions_kind")
        ),
        sa.CheckConstraint(
            "(kind IN ('undo', 'redo', 'restore')) = (target_number IS NOT NULL)",
            name=op.f("ck_studio_revisions_target_matches_kind"),
        ),
        sa.CheckConstraint(
            "target_number IS NULL OR target_number BETWEEN 1 AND number - 1",
            name=op.f("ck_studio_revisions_target_earlier"),
        ),
        sa.CheckConstraint("char_length(summary) <= 200", name=op.f("ck_studio_revisions_summary_length")),
        sa.CheckConstraint("op_count BETWEEN 0 AND 2000", name=op.f("ck_studio_revisions_op_count_range")),
        sa.CheckConstraint("jsonb_typeof(payload) = 'object'", name=op.f("ck_studio_revisions_payload_object")),
        sa.CheckConstraint("kind <> 'create' OR has_snapshot", name=op.f("ck_studio_revisions_create_has_snapshot")),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["studio_projects.id"],
            name=op.f("fk_studio_revisions_project_id_studio_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_studio_revisions_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_studio_revisions")),
        sa.UniqueConstraint("project_id", "number", name=op.f("uq_studio_revisions_project_id_number")),
    )
    op.create_index("ix_studio_revisions_user_id", "studio_revisions", ["user_id"], unique=False)
    op.create_index(
        "ix_studio_revisions_project_id_number_snapshots",
        "studio_revisions",
        ["project_id", "number"],
        unique=False,
        postgresql_where=sa.text("has_snapshot"),
    )
    op.execute(REVISIONS_APPEND_ONLY)


def create_assets() -> None:
    op.create_table(
        "studio_assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("source_job_id", sa.Uuid(), nullable=True),
        sa.Column("source_aspect", sa.Text(), nullable=True),
        sa.Column("original_extension", sa.Text(), nullable=False),
        sa.Column("original_size_bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("has_audio", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("proxy_extension", sa.Text(), nullable=True),
        sa.Column("thumbnail_count", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("transcript_status", sa.Text(), server_default=sa.text("'none'"), nullable=False),
        sa.Column("ai_disclosure", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("screened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dispatch_attempts", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        *timestamps(),
        sa.CheckConstraint("source IN ('upload', 'motionile_job')", name=op.f("ck_studio_assets_source")),
        sa.CheckConstraint("kind IN ('video', 'audio', 'image')", name=op.f("ck_studio_assets_kind")),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'ready', 'failed')", name=op.f("ck_studio_assets_status")
        ),
        sa.CheckConstraint(
            "transcript_status IN ('none', 'pending', 'ready', 'unavailable', 'limit_reached')",
            name=op.f("ck_studio_assets_transcript_status"),
        ),
        sa.CheckConstraint("char_length(label) BETWEEN 1 AND 120", name=op.f("ck_studio_assets_label_length")),
        sa.CheckConstraint(
            "(source = 'motionile_job') = (source_aspect IS NOT NULL)",
            name=op.f("ck_studio_assets_job_source_consistent"),
        ),
        sa.CheckConstraint(
            "source_aspect IS NULL OR source_aspect IN ('16:9', '9:16', '1:1')",
            name=op.f("ck_studio_assets_source_aspect"),
        ),
        sa.CheckConstraint(
            "original_extension ~ '^[a-z0-9]{1,8}$'", name=op.f("ck_studio_assets_original_extension_format")
        ),
        sa.CheckConstraint(
            "proxy_extension IS NULL OR proxy_extension IN ('mp4', 'm4a')",
            name=op.f("ck_studio_assets_proxy_extension"),
        ),
        sa.CheckConstraint("original_size_bytes >= 0", name=op.f("ck_studio_assets_original_size_non_negative")),
        sa.CheckConstraint(
            "ai_disclosure IS NULL OR ai_disclosure IN ('ai_assisted', 'realistic_synthetic')",
            name=op.f("ck_studio_assets_ai_disclosure"),
        ),
        sa.CheckConstraint(
            "(duration_ms IS NULL OR duration_ms > 0) AND (width IS NULL OR width > 0) "
            "AND (height IS NULL OR height > 0)",
            name=op.f("ck_studio_assets_dimensions_positive"),
        ),
        sa.CheckConstraint(
            "status <> 'ready' OR duration_ms IS NOT NULL OR kind = 'image'",
            name=op.f("ck_studio_assets_ready_has_duration"),
        ),
        sa.CheckConstraint("thumbnail_count BETWEEN 0 AND 20", name=op.f("ck_studio_assets_thumbnail_count_range")),
        sa.CheckConstraint("dispatch_attempts BETWEEN 0 AND 20", name=op.f("ck_studio_assets_dispatch_attempts_range")),
        sa.CheckConstraint(
            "status NOT IN ('processing', 'ready') OR screened_at IS NOT NULL",
            name=op.f("ck_studio_assets_screened_before_processing"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR error_code IS NOT NULL", name=op.f("ck_studio_assets_failed_has_error")
        ),
        sa.CheckConstraint(ERROR_CODE_FORMAT, name=op.f("ck_studio_assets_error_code_format")),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["studio_projects.id"],
            name=op.f("fk_studio_assets_project_id_studio_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_studio_assets_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["source_job_id"], ["jobs.id"], name=op.f("fk_studio_assets_source_job_id_jobs"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_studio_assets")),
    )
    op.create_index(
        "ix_studio_assets_project_id_created_at", "studio_assets", ["project_id", "created_at"], unique=False
    )
    op.create_index("ix_studio_assets_user_id", "studio_assets", ["user_id"], unique=False)
    op.create_index("ix_studio_assets_source_job_id", "studio_assets", ["source_job_id"], unique=False)
    op.create_index(
        "ix_studio_assets_status_updated_at",
        "studio_assets",
        ["status", "updated_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('pending', 'processing')"),
    )


def create_exports() -> None:
    op.create_table(
        "studio_exports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("project_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("checkpoint", sa.Text(), nullable=True),
        sa.Column("progress", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("resolution", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        jsonb("document"),
        sa.Column("credits_estimated", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("credits_reserved", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("credits_charged", sa.BigInteger(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("ai_disclosure", sa.Text(), nullable=True),
        sa.Column("c2pa_status", sa.Text(), server_default=sa.text("'unsigned'"), nullable=False),
        sa.Column("c2pa_trust", sa.Text(), nullable=True),
        sa.Column("c2pa_manifest_sha256", sa.LargeBinary(), nullable=True),
        sa.Column("c2pa_signed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.LargeBinary(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dispatch_attempts", sa.SmallInteger(), server_default="0", nullable=False),
        *timestamps(),
        sa.CheckConstraint(
            "status IN ('queued', 'preparing', 'encoding', 'signing', 'storing', 'completed', 'failed', 'cancelled')",
            name=op.f("ck_studio_exports_status"),
        ),
        sa.CheckConstraint(
            "checkpoint IS NULL OR checkpoint IN ('encoded', 'signed', 'stored')",
            name=op.f("ck_studio_exports_checkpoint"),
        ),
        sa.CheckConstraint("resolution IN ('720p', '1080p')", name=op.f("ck_studio_exports_resolution")),
        sa.CheckConstraint("source IN ('web', 'mcp')", name=op.f("ck_studio_exports_source")),
        sa.CheckConstraint("progress BETWEEN 0 AND 100", name=op.f("ck_studio_exports_progress_range")),
        sa.CheckConstraint("project_version >= 1", name=op.f("ck_studio_exports_project_version_positive")),
        sa.CheckConstraint("duration_ms BETWEEN 1 AND 1800000", name=op.f("ck_studio_exports_duration_range")),
        sa.CheckConstraint("width > 0 AND height > 0", name=op.f("ck_studio_exports_dimensions_positive")),
        sa.CheckConstraint(
            "credits_estimated >= 0 AND credits_reserved >= 0 AND (credits_charged IS NULL OR credits_charged >= 0)",
            name=op.f("ck_studio_exports_credits_non_negative"),
        ),
        sa.CheckConstraint(
            "credits_charged IS NULL OR credits_charged <= credits_reserved",
            name=op.f("ck_studio_exports_charge_within_reservation"),
        ),
        sa.CheckConstraint("jsonb_typeof(document) = 'object'", name=op.f("ck_studio_exports_document_object")),
        sa.CheckConstraint(
            "(status IN ('completed', 'failed', 'cancelled')) = (completed_at IS NOT NULL)",
            name=op.f("ck_studio_exports_terminal_has_completed_at"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR error_code IS NOT NULL", name=op.f("ck_studio_exports_failed_has_error")
        ),
        sa.CheckConstraint(
            "status <> 'completed' OR checkpoint = 'stored'", name=op.f("ck_studio_exports_completed_is_stored")
        ),
        sa.CheckConstraint(ERROR_CODE_FORMAT, name=op.f("ck_studio_exports_error_code_format")),
        sa.CheckConstraint(
            "error_message IS NULL OR char_length(error_message) <= 500",
            name=op.f("ck_studio_exports_error_message_length"),
        ),
        sa.CheckConstraint(
            "idempotency_key IS NULL OR char_length(idempotency_key) BETWEEN 1 AND 300",
            name=op.f("ck_studio_exports_idempotency_key_length"),
        ),
        sa.CheckConstraint(
            "ai_disclosure IS NULL OR ai_disclosure IN ('ai_assisted', 'realistic_synthetic')",
            name=op.f("ck_studio_exports_ai_disclosure"),
        ),
        sa.CheckConstraint(
            "c2pa_status IN ('unsigned', 'verified', 'failed')", name=op.f("ck_studio_exports_c2pa_status")
        ),
        sa.CheckConstraint(
            "c2pa_trust IS NULL OR c2pa_trust IN ('trusted', 'untrusted')", name=op.f("ck_studio_exports_c2pa_trust")
        ),
        sa.CheckConstraint(
            "c2pa_manifest_sha256 IS NULL OR octet_length(c2pa_manifest_sha256) = 32",
            name=op.f("ck_studio_exports_c2pa_manifest_sha256_length"),
        ),
        sa.CheckConstraint(
            "size_bytes IS NULL OR size_bytes >= 0", name=op.f("ck_studio_exports_size_bytes_non_negative")
        ),
        sa.CheckConstraint("sha256 IS NULL OR octet_length(sha256) = 32", name=op.f("ck_studio_exports_sha256_length")),
        sa.CheckConstraint(
            "dispatch_attempts BETWEEN 0 AND 20", name=op.f("ck_studio_exports_dispatch_attempts_range")
        ),
        sa.CheckConstraint(
            "delivered_at IS NULL OR status = 'completed'", name=op.f("ck_studio_exports_delivered_only_when_completed")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["studio_projects.id"],
            name=op.f("fk_studio_exports_project_id_studio_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_studio_exports_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_studio_exports")),
        sa.UniqueConstraint("user_id", "idempotency_key", name=op.f("uq_studio_exports_user_id_idempotency_key")),
    )
    op.create_index(
        "ix_studio_exports_project_id_created_at", "studio_exports", ["project_id", "created_at"], unique=False
    )
    op.create_index(
        "ix_studio_exports_user_id_created_at_id", "studio_exports", ["user_id", "created_at", "id"], unique=False
    )
    op.create_index(
        "ix_studio_exports_active_updated_at",
        "studio_exports",
        ["status", "updated_at"],
        unique=False,
        postgresql_where=sa.text("status NOT IN ('completed', 'failed', 'cancelled')"),
    )
    op.create_index(
        "ix_studio_exports_undelivered_updated_at",
        "studio_exports",
        ["updated_at"],
        unique=False,
        postgresql_where=sa.text("status = 'completed' AND delivered_at IS NULL"),
    )


def upgrade() -> None:
    create_projects()
    create_revisions()
    create_assets()
    create_exports()
    for (table, name), condition in scope_rules((*EARLIER_SCOPES, *STUDIO_SCOPES)).items():
        replace_check(table, name, condition)
    replace_check("integration_usage", "ck_integration_usage_reference_type", STUDIO_REFERENCE_TYPES)
    op.add_column("usage_records", sa.Column("audio_ms", sa.BigInteger(), server_default="0", nullable=False))
    replace_check("usage_records", "ck_usage_records_counters_non_negative", USAGE_COUNTERS_WITH_AUDIO)


def downgrade() -> None:
    op.execute(REFUSE_DOWNGRADE_WITH_STUDIO_VALUES)
    replace_check("usage_records", "ck_usage_records_counters_non_negative", EARLIER_USAGE_COUNTERS)
    op.drop_column("usage_records", "audio_ms")
    replace_check("integration_usage", "ck_integration_usage_reference_type", EARLIER_REFERENCE_TYPES)
    for (table, name), condition in scope_rules(EARLIER_SCOPES).items():
        replace_check(table, name, condition)
    op.drop_table("studio_exports")
    op.drop_table("studio_assets")
    op.execute("DROP TRIGGER IF EXISTS trg_studio_revisions_append_only ON studio_revisions")
    op.drop_table("studio_revisions")
    op.drop_table("studio_projects")
