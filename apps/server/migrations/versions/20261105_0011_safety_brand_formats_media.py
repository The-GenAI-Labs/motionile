from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

SUBJECT_TYPES = (
    "query",
    "revision_instruction",
    "storyboard_edit",
    "storyboard",
    "narration",
    "on_screen_text",
    "caption",
    "article",
    "memory",
    "skill",
    "knowledge_chunk",
    "web_result",
    "mcp_input",
    "contact_message",
    "content_report",
    "publish_caption",
    "generation_prompt",
    "stock_query",
    "brand_text",
    "pronunciation",
    "image_generated",
    "image_stock",
    "clip_frame",
    "avatar",
    "logo",
    "skill_file",
    "scene_image",
    "knowledge_document",
    "voice_sample",
    "consent_recording",
    "music_track",
    "render_upload",
)
CHECK_TYPES = ("moderation", "injection", "child_safety", "malware", "likeness")
DECISIONS = ("allow", "review", "block")
EXCERPT_CHECK_TYPES = ("moderation", "injection", "likeness")
REVIEW_STATUSES = ("open", "approved", "rejected")
TONE_PRESETS = ("friendly", "professional", "playful", "bold", "calm", "authoritative", "custom")
FONT_CATEGORIES = ("sans", "serif", "display", "mono")
FONT_SCRIPTS = ("latin", "devanagari")
FONT_WEIGHTS = (100, 200, 300, 400, 500, 600, 700, 800, 900)
BRAND_PROFILE_OBJECT_COLUMNS = (
    "palette",
    "logo_variants",
    "intro",
    "watermark",
    "caption_style",
    "end_card",
    "pronunciation_sync",
)
EARLIER_ASSET_KINDS = (
    "video",
    "audio",
    "image",
    "subtitle",
    "thumbnail",
    "voice_sample",
    "skill_file",
    "avatar",
    "html",
    "knowledge_document",
)
NEW_ASSET_KINDS = ("logo", "scene_image", "scene_sequence", "media_original")
EARLIER_JOB_STATUSES = (
    "queued",
    "planning",
    "awaiting_approval",
    "voicing",
    "generating",
    "validating",
    "rendering",
    "completed",
    "failed",
    "cancelled",
)
JOB_STATUSES = (
    "queued",
    "planning",
    "awaiting_approval",
    "held",
    "voicing",
    "generating",
    "validating",
    "rendering",
    "completed",
    "failed",
    "cancelled",
)
EARLIER_SKILL_LAYERS = ("style", "visual", "domain")
SKILL_LAYERS = ("style", "visual", "domain", "format")
DISCLOSURE_METHODS = ("platform_field", "caption_line", "article_line", "content_credentials", "creator_in_app")
SAFETY_PERMISSIONS = (
    ("safety.review", "Review held content and read safety statistics"),
    ("safety.settings", "Change moderation thresholds, fail-closed switches and the classifier"),
    ("brand.fonts.manage", "Curate the brand font library and its licence records"),
)
FIRST_SAFETY_PERMISSION_INDEX = 29
ASSET_COLUMNS = ("moderation_event_id", "provenance", "provenance_source")
ASSET_CHECKS = ("ck_assets_provenance_has_source", "ck_assets_provenance_object", "ck_assets_provenance_source")
RENDITION_COLUMNS = ("c2pa_signed_at", "c2pa_manifest_sha256", "c2pa_trust", "c2pa_status")
RENDITION_CHECKS = (
    "ck_renditions_c2pa_verified_consistent",
    "ck_renditions_c2pa_manifest_sha256_length",
    "ck_renditions_c2pa_trust",
    "ck_renditions_c2pa_status",
)
JOB_COLUMNS = ("brand_profile_id", "ai_disclosure")
PUBLICATION_TARGET_COLUMNS = ("ai_disclosure_method", "ai_disclosure_applied", "ai_disclosure_required")
PUBLICATION_TARGET_CHECKS = (
    "ck_publication_targets_ai_disclosure_method_consistent",
    "ck_publication_targets_ai_disclosure_required_applied",
    "ck_publication_targets_ai_disclosure_method",
)
CREATE_MODERATION_EVENTS_TRIGGER = (
    "CREATE TRIGGER trg_moderation_events_append_only BEFORE UPDATE OR DELETE ON moderation_events "
    "FOR EACH ROW EXECUTE FUNCTION forbid_append_only_mutation()"
)
DROP_MODERATION_EVENTS_TRIGGER = "DROP TRIGGER IF EXISTS trg_moderation_events_append_only ON moderation_events"
REFUSE_DOWNGRADE_WITH_PHASE_13_DATA = """DO $guard$
BEGIN
    IF EXISTS (SELECT 1 FROM moderation_events WHERE check_type = 'child_safety') THEN
        RAISE EXCEPTION 'moderation_events holds child_safety evidence; 0011 cannot be downgraded'
            USING ERRCODE = 'object_in_use';
    END IF;
    IF EXISTS (SELECT 1 FROM safety_reviews WHERE legal_hold_until IS NOT NULL) THEN
        RAISE EXCEPTION 'safety_reviews holds a legal hold; 0011 cannot be downgraded'
            USING ERRCODE = 'object_in_use';
    END IF;
    IF EXISTS (SELECT 1 FROM jobs WHERE status = 'held') THEN
        RAISE EXCEPTION 'jobs holds held jobs; 0011 cannot be downgraded'
            USING ERRCODE = 'object_in_use';
    END IF;
    IF EXISTS (SELECT 1 FROM skills WHERE layer = 'format')
        OR EXISTS (SELECT 1 FROM skill_versions WHERE layer = 'format') THEN
        RAISE EXCEPTION 'skills holds format skills; 0011 cannot be downgraded'
            USING ERRCODE = 'object_in_use';
    END IF;
    IF EXISTS (SELECT 1 FROM assets WHERE kind IN ('logo', 'scene_image', 'scene_sequence', 'media_original')) THEN
        RAISE EXCEPTION 'assets holds logo or scene media assets; 0011 cannot be downgraded'
            USING ERRCODE = 'object_in_use';
    END IF;
END
$guard$"""


def sql_values(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


SUBJECT_TYPE_CHECK = f"subject_type IN ({sql_values(SUBJECT_TYPES)})"
INSERT_ADMIN_SAFETY_PERMISSIONS = (
    "INSERT INTO role_permissions (role_id, permission_id) "
    "SELECT roles.id, permissions.id FROM roles CROSS JOIN permissions "
    "WHERE roles.key = 'admin' AND permissions.key IN ('safety.review', 'brand.fonts.manage')"
)
DELETE_SAFETY_PERMISSIONS = (
    "DELETE FROM permissions WHERE key IN ('safety.review', 'safety.settings', 'brand.fonts.manage')"
)


def timestamps() -> list[sa.Column[datetime]]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def jsonb_object_column(name: str) -> sa.Column[object]:
    return sa.Column(
        name, postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False
    )


def create_moderation_events() -> None:
    op.create_table(
        "moderation_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("subject_type", sa.Text(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column("check_type", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("reason_code", sa.Text(), nullable=True),
        sa.Column("top_category", sa.Text(), nullable=True),
        jsonb_object_column("category_scores"),
        sa.Column("content_sha256", sa.LargeBinary(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("request_id", sa.Text(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(SUBJECT_TYPE_CHECK, name=op.f("ck_moderation_events_subject_type")),
        sa.CheckConstraint(f"check_type IN ({sql_values(CHECK_TYPES)})", name=op.f("ck_moderation_events_check_type")),
        sa.CheckConstraint("provider ~ '^[a-z][a-z0-9_]{1,39}$'", name=op.f("ck_moderation_events_provider_format")),
        sa.CheckConstraint(
            "model IS NULL OR char_length(model) BETWEEN 1 AND 100", name=op.f("ck_moderation_events_model_length")
        ),
        sa.CheckConstraint(f"decision IN ({sql_values(DECISIONS)})", name=op.f("ck_moderation_events_decision")),
        sa.CheckConstraint(
            "reason_code IS NULL OR reason_code ~ '^[a-z][a-z0-9_]{1,59}$'",
            name=op.f("ck_moderation_events_reason_code_format"),
        ),
        sa.CheckConstraint(
            "top_category IS NULL OR char_length(top_category) BETWEEN 1 AND 64",
            name=op.f("ck_moderation_events_top_category_length"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(category_scores) = 'object'", name=op.f("ck_moderation_events_category_scores_object")
        ),
        sa.CheckConstraint(
            "octet_length(content_sha256) = 32", name=op.f("ck_moderation_events_content_sha256_length")
        ),
        sa.CheckConstraint(
            "excerpt IS NULL OR char_length(excerpt) BETWEEN 1 AND 200",
            name=op.f("ck_moderation_events_excerpt_length"),
        ),
        sa.CheckConstraint(
            f"excerpt IS NULL OR check_type IN ({sql_values(EXCERPT_CHECK_TYPES)})",
            name=op.f("ck_moderation_events_excerpt_text_checks"),
        ),
        sa.CheckConstraint(
            "request_id IS NULL OR char_length(request_id) BETWEEN 1 AND 128",
            name=op.f("ck_moderation_events_request_id_length"),
        ),
        sa.CheckConstraint(
            "latency_ms IS NULL OR latency_ms >= 0", name=op.f("ck_moderation_events_latency_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_moderation_events_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_moderation_events_job_id_jobs"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_moderation_events")),
    )
    op.create_index(op.f("ix_moderation_events_user_id_created_at"), "moderation_events", ["user_id", "created_at"])
    op.create_index(
        op.f("ix_moderation_events_subject_type_subject_id_created_at"),
        "moderation_events",
        ["subject_type", "subject_id", "created_at"],
    )
    op.create_index(
        op.f("ix_moderation_events_check_type_decision_created_at"),
        "moderation_events",
        ["check_type", "decision", "created_at"],
    )
    op.create_index(op.f("ix_moderation_events_job_id"), "moderation_events", ["job_id"])
    op.create_index(op.f("ix_moderation_events_created_at"), "moderation_events", ["created_at"])
    op.execute(CREATE_MODERATION_EVENTS_TRIGGER)


def create_safety_reviews() -> None:
    op.create_table(
        "safety_reviews",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("subject_type", sa.Text(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'open'"), nullable=False),
        sa.Column("reviewer_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_restricted", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("legal_hold_until", sa.DateTime(timezone=True), nullable=True),
        *timestamps(),
        sa.CheckConstraint(SUBJECT_TYPE_CHECK, name=op.f("ck_safety_reviews_subject_type")),
        sa.CheckConstraint(f"status IN ({sql_values(REVIEW_STATUSES)})", name=op.f("ck_safety_reviews_status")),
        sa.CheckConstraint(
            "(status = 'open') = (resolved_at IS NULL)", name=op.f("ck_safety_reviews_resolution_consistent")
        ),
        sa.CheckConstraint(
            "reviewer_id IS NULL OR resolved_at IS NOT NULL", name=op.f("ck_safety_reviews_reviewer_consistent")
        ),
        sa.CheckConstraint(
            "legal_hold_until IS NULL OR is_restricted", name=op.f("ck_safety_reviews_legal_hold_restricted")
        ),
        sa.CheckConstraint(
            "notes IS NULL OR char_length(notes) BETWEEN 1 AND 2000", name=op.f("ck_safety_reviews_notes_length")
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["moderation_events.id"],
            name=op.f("fk_safety_reviews_event_id_moderation_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_safety_reviews_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_safety_reviews_job_id_jobs"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"], ["users.id"], name=op.f("fk_safety_reviews_reviewer_id_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_safety_reviews")),
        sa.UniqueConstraint("event_id", name=op.f("uq_safety_reviews_event_id")),
    )
    op.create_index(op.f("ix_safety_reviews_status_created_at"), "safety_reviews", ["status", "created_at"])
    op.create_index(op.f("ix_safety_reviews_user_id_created_at"), "safety_reviews", ["user_id", "created_at"])
    op.create_index(op.f("ix_safety_reviews_reviewer_id"), "safety_reviews", ["reviewer_id"])
    op.create_index(op.f("ix_safety_reviews_job_id"), "safety_reviews", ["job_id"])
    op.create_index(
        op.f("ix_safety_reviews_legal_hold_until"),
        "safety_reviews",
        ["legal_hold_until"],
        postgresql_where=sa.text("legal_hold_until IS NOT NULL"),
    )
    op.create_index(
        op.f("ix_safety_reviews_resolved_at"),
        "safety_reviews",
        ["resolved_at"],
        postgresql_where=sa.text("resolved_at IS NOT NULL"),
    )


def create_brand_fonts() -> None:
    weights = ", ".join(str(weight) for weight in FONT_WEIGHTS)
    op.create_table(
        "brand_fonts",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("family", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("scripts", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("weights", postgresql.ARRAY(sa.SmallInteger()), nullable=False),
        sa.Column("is_variable", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("license_name", sa.Text(), nullable=False),
        sa.Column("license_url", sa.Text(), nullable=False),
        sa.Column("upstream_url", sa.Text(), nullable=False),
        sa.Column("source_package", sa.Text(), nullable=False),
        sa.Column("source_version", sa.Text(), nullable=False),
        sa.Column("reserved_font_name", sa.Text(), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("sort_order", sa.SmallInteger(), server_default="0", nullable=False),
        *timestamps(),
        sa.CheckConstraint(
            "key ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND char_length(key) <= 64", name=op.f("ck_brand_fonts_key_format")
        ),
        sa.CheckConstraint("family ~ '^[A-Za-z0-9][A-Za-z0-9 ]{0,79}$'", name=op.f("ck_brand_fonts_family_format")),
        sa.CheckConstraint(f"category IN ({sql_values(FONT_CATEGORIES)})", name=op.f("ck_brand_fonts_category")),
        sa.CheckConstraint(
            f"cardinality(scripts) >= 1 AND scripts <@ ARRAY[{sql_values(FONT_SCRIPTS)}]::text[]",
            name=op.f("ck_brand_fonts_scripts_valid"),
        ),
        sa.CheckConstraint(
            f"cardinality(weights) BETWEEN 1 AND 9 AND weights <@ ARRAY[{weights}]::smallint[]",
            name=op.f("ck_brand_fonts_weights_valid"),
        ),
        sa.CheckConstraint(
            r"char_length(license_name) BETWEEN 1 AND 120 AND license_url ~ '^https://[^\s]+$' "
            "AND char_length(license_url) <= 2000",
            name=op.f("ck_brand_fonts_license_recorded"),
        ),
        sa.CheckConstraint(
            r"upstream_url ~ '^https://[^\s]+$' AND char_length(upstream_url) <= 2000",
            name=op.f("ck_brand_fonts_upstream_url_format"),
        ),
        sa.CheckConstraint(
            "char_length(source_package) BETWEEN 1 AND 120 AND char_length(source_version) BETWEEN 1 AND 40",
            name=op.f("ck_brand_fonts_source_recorded"),
        ),
        sa.CheckConstraint(
            "reserved_font_name IS NULL OR char_length(reserved_font_name) BETWEEN 1 AND 80",
            name=op.f("ck_brand_fonts_reserved_font_name_length"),
        ),
        sa.CheckConstraint("sort_order >= 0", name=op.f("ck_brand_fonts_sort_order_non_negative")),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_brand_fonts")),
    )


def create_brand_profiles() -> None:
    op.create_table(
        "brand_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("niche", sa.Text(), nullable=True),
        sa.Column("audience", sa.Text(), nullable=True),
        sa.Column("tone_preset", sa.Text(), server_default=sa.text("'friendly'"), nullable=False),
        sa.Column("tone_notes", sa.Text(), nullable=True),
        sa.Column("language", sa.Text(), server_default=sa.text("'en'"), nullable=False),
        sa.Column("palette", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("heading_font", sa.Text(), nullable=False),
        sa.Column("body_font", sa.Text(), nullable=False),
        sa.Column("logo_asset_id", sa.Uuid(), nullable=True),
        jsonb_object_column("logo_variants"),
        jsonb_object_column("intro"),
        jsonb_object_column("watermark"),
        jsonb_object_column("caption_style"),
        jsonb_object_column("end_card"),
        sa.Column("default_hashtags", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("banned_words", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "pronunciations",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        jsonb_object_column("pronunciation_sync"),
        *timestamps(),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 80", name=op.f("ck_brand_profiles_name_length")),
        sa.CheckConstraint(
            "niche IS NULL OR char_length(niche) BETWEEN 1 AND 120", name=op.f("ck_brand_profiles_niche_length")
        ),
        sa.CheckConstraint(
            "audience IS NULL OR char_length(audience) BETWEEN 1 AND 200",
            name=op.f("ck_brand_profiles_audience_length"),
        ),
        sa.CheckConstraint(f"tone_preset IN ({sql_values(TONE_PRESETS)})", name=op.f("ck_brand_profiles_tone_preset")),
        sa.CheckConstraint(
            "tone_notes IS NULL OR char_length(tone_notes) BETWEEN 1 AND 500",
            name=op.f("ck_brand_profiles_tone_notes_length"),
        ),
        sa.CheckConstraint("language ~ '^[a-z]{2,3}(-[A-Z]{2})?$'", name=op.f("ck_brand_profiles_language_format")),
        *(
            sa.CheckConstraint(f"jsonb_typeof({column}) = 'object'", name=op.f(f"ck_brand_profiles_{column}_object"))
            for column in BRAND_PROFILE_OBJECT_COLUMNS
        ),
        sa.CheckConstraint("cardinality(default_hashtags) <= 30", name=op.f("ck_brand_profiles_default_hashtags_size")),
        sa.CheckConstraint("cardinality(banned_words) <= 200", name=op.f("ck_brand_profiles_banned_words_size")),
        sa.CheckConstraint(
            "CASE WHEN jsonb_typeof(pronunciations) = 'array' THEN jsonb_array_length(pronunciations) <= 200 "
            "ELSE false END",
            name=op.f("ck_brand_profiles_pronunciations_array"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_brand_profiles_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["heading_font"],
            ["brand_fonts.key"],
            name=op.f("fk_brand_profiles_heading_font_brand_fonts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["body_font"],
            ["brand_fonts.key"],
            name=op.f("fk_brand_profiles_body_font_brand_fonts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["logo_asset_id"],
            ["assets.id"],
            name=op.f("fk_brand_profiles_logo_asset_id_assets"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_brand_profiles")),
        sa.UniqueConstraint("user_id", "name", name=op.f("uq_brand_profiles_user_id_name")),
    )
    op.create_index(
        op.f("ix_brand_profiles_user_id_default"),
        "brand_profiles",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.create_index(op.f("ix_brand_profiles_user_id_created_at_id"), "brand_profiles", ["user_id", "created_at", "id"])
    op.create_index(op.f("ix_brand_profiles_logo_asset_id"), "brand_profiles", ["logo_asset_id"])
    op.create_index(op.f("ix_brand_profiles_heading_font"), "brand_profiles", ["heading_font"])
    op.create_index(op.f("ix_brand_profiles_body_font"), "brand_profiles", ["body_font"])


def create_scene_media() -> None:
    op.create_table(
        "scene_media",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("request_key", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=True),
        sa.Column("sequence_asset_id", sa.Uuid(), nullable=True),
        jsonb_object_column("variants"),
        sa.Column("attempts", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("failure_code", sa.Text(), nullable=True),
        *timestamps(),
        sa.CheckConstraint("request_key ~ '^[a-z][a-z0-9-]{0,31}$'", name=op.f("ck_scene_media_request_key_format")),
        sa.CheckConstraint(
            "role IN ('background', 'illustration', 'photo', 'b-roll', 'icon')", name=op.f("ck_scene_media_role")
        ),
        sa.CheckConstraint(
            "source IS NULL OR source IN ('generated', 'stock', 'user_upload')", name=op.f("ck_scene_media_source")
        ),
        sa.CheckConstraint("status IN ('pending', 'ready', 'fallback', 'removed')", name=op.f("ck_scene_media_status")),
        sa.CheckConstraint("jsonb_typeof(variants) = 'object'", name=op.f("ck_scene_media_variants_object")),
        sa.CheckConstraint("attempts BETWEEN 0 AND 5", name=op.f("ck_scene_media_attempts_range")),
        sa.CheckConstraint(
            "failure_code IS NULL OR failure_code ~ '^[a-z][a-z0-9_]{1,59}$'",
            name=op.f("ck_scene_media_failure_code_format"),
        ),
        sa.CheckConstraint(
            "status <> 'ready' OR asset_id IS NOT NULL OR sequence_asset_id IS NOT NULL",
            name=op.f("ck_scene_media_ready_has_asset"),
        ),
        sa.CheckConstraint("status <> 'ready' OR source IS NOT NULL", name=op.f("ck_scene_media_ready_has_source")),
        sa.ForeignKeyConstraint(
            ["scene_id"], ["scenes.id"], name=op.f("fk_scene_media_scene_id_scenes"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_scene_media_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["assets.id"],
            name=op.f("fk_scene_media_asset_id_assets"),
            ondelete="NO ACTION",
            deferrable=True,
            initially="DEFERRED",
        ),
        sa.ForeignKeyConstraint(
            ["sequence_asset_id"],
            ["assets.id"],
            name=op.f("fk_scene_media_sequence_asset_id_assets"),
            ondelete="NO ACTION",
            deferrable=True,
            initially="DEFERRED",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scene_media")),
        sa.UniqueConstraint("scene_id", "request_key", name=op.f("uq_scene_media_scene_id_request_key")),
    )
    op.create_index(op.f("ix_scene_media_user_id"), "scene_media", ["user_id"])
    op.create_index(op.f("ix_scene_media_asset_id"), "scene_media", ["asset_id"])
    op.create_index(op.f("ix_scene_media_sequence_asset_id"), "scene_media", ["sequence_asset_id"])


def replace_check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, condition)


def expand_assets() -> None:
    op.add_column("assets", sa.Column("provenance_source", sa.Text(), nullable=True))
    op.add_column("assets", sa.Column("provenance", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("assets", sa.Column("moderation_event_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_assets_moderation_event_id_moderation_events"),
        "assets",
        "moderation_events",
        ["moderation_event_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_assets_moderation_event_id"), "assets", ["moderation_event_id"])
    op.create_check_constraint(
        op.f("ck_assets_provenance_source"),
        "assets",
        "provenance_source IS NULL OR provenance_source IN ('generated', 'stock', 'user_upload', 'rendered')",
    )
    op.create_check_constraint(
        op.f("ck_assets_provenance_object"), "assets", "provenance IS NULL OR jsonb_typeof(provenance) = 'object'"
    )
    op.create_check_constraint(
        op.f("ck_assets_provenance_has_source"), "assets", "provenance IS NULL OR provenance_source IS NOT NULL"
    )
    replace_check("assets", "ck_assets_kind", f"kind IN ({sql_values((*EARLIER_ASSET_KINDS, *NEW_ASSET_KINDS))})")


def contract_assets() -> None:
    replace_check("assets", "ck_assets_kind", f"kind IN ({sql_values(EARLIER_ASSET_KINDS)})")
    for name in ASSET_CHECKS:
        op.drop_constraint(op.f(name), "assets", type_="check")
    op.drop_index(op.f("ix_assets_moderation_event_id"), table_name="assets")
    op.drop_constraint(op.f("fk_assets_moderation_event_id_moderation_events"), "assets", type_="foreignkey")
    for column in ASSET_COLUMNS:
        op.drop_column("assets", column)


def expand_renditions() -> None:
    op.add_column(
        "renditions", sa.Column("c2pa_status", sa.Text(), server_default=sa.text("'unsigned'"), nullable=False)
    )
    op.add_column("renditions", sa.Column("c2pa_trust", sa.Text(), nullable=True))
    op.add_column("renditions", sa.Column("c2pa_manifest_sha256", sa.LargeBinary(), nullable=True))
    op.add_column("renditions", sa.Column("c2pa_signed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        op.f("ck_renditions_c2pa_status"), "renditions", "c2pa_status IN ('unsigned', 'verified', 'failed')"
    )
    op.create_check_constraint(
        op.f("ck_renditions_c2pa_trust"), "renditions", "c2pa_trust IS NULL OR c2pa_trust IN ('trusted', 'untrusted')"
    )
    op.create_check_constraint(
        op.f("ck_renditions_c2pa_manifest_sha256_length"),
        "renditions",
        "c2pa_manifest_sha256 IS NULL OR octet_length(c2pa_manifest_sha256) = 32",
    )
    op.create_check_constraint(
        op.f("ck_renditions_c2pa_verified_consistent"),
        "renditions",
        "(c2pa_status = 'verified') = (c2pa_trust IS NOT NULL) AND (c2pa_status <> 'verified' "
        "OR (c2pa_manifest_sha256 IS NOT NULL AND c2pa_signed_at IS NOT NULL))",
    )


def contract_renditions() -> None:
    for name in RENDITION_CHECKS:
        op.drop_constraint(op.f(name), "renditions", type_="check")
    for column in RENDITION_COLUMNS:
        op.drop_column("renditions", column)


def expand_jobs() -> None:
    op.add_column("jobs", sa.Column("ai_disclosure", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("brand_profile_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_jobs_brand_profile_id_brand_profiles"),
        "jobs",
        "brand_profiles",
        ["brand_profile_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_jobs_brand_profile_id"), "jobs", ["brand_profile_id"])
    op.create_check_constraint(
        op.f("ck_jobs_ai_disclosure"),
        "jobs",
        "ai_disclosure IS NULL OR ai_disclosure IN ('ai_assisted', 'realistic_synthetic')",
    )
    replace_check("jobs", "ck_jobs_status", f"status IN ({sql_values(JOB_STATUSES)})")


def contract_jobs() -> None:
    replace_check("jobs", "ck_jobs_status", f"status IN ({sql_values(EARLIER_JOB_STATUSES)})")
    op.drop_constraint(op.f("ck_jobs_ai_disclosure"), "jobs", type_="check")
    op.drop_index(op.f("ix_jobs_brand_profile_id"), table_name="jobs")
    op.drop_constraint(op.f("fk_jobs_brand_profile_id_brand_profiles"), "jobs", type_="foreignkey")
    for column in JOB_COLUMNS:
        op.drop_column("jobs", column)


def expand_publication_targets() -> None:
    op.add_column(
        "publication_targets",
        sa.Column("ai_disclosure_required", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "publication_targets",
        sa.Column("ai_disclosure_applied", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("publication_targets", sa.Column("ai_disclosure_method", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_publication_targets_ai_disclosure_method"),
        "publication_targets",
        f"ai_disclosure_method IS NULL OR ai_disclosure_method IN ({sql_values(DISCLOSURE_METHODS)})",
    )
    op.create_check_constraint(
        op.f("ck_publication_targets_ai_disclosure_required_applied"),
        "publication_targets",
        "NOT ai_disclosure_required OR ai_disclosure_applied",
    )
    op.create_check_constraint(
        op.f("ck_publication_targets_ai_disclosure_method_consistent"),
        "publication_targets",
        "ai_disclosure_applied = (ai_disclosure_method IS NOT NULL)",
    )


def contract_publication_targets() -> None:
    for name in PUBLICATION_TARGET_CHECKS:
        op.drop_constraint(op.f(name), "publication_targets", type_="check")
    for column in PUBLICATION_TARGET_COLUMNS:
        op.drop_column("publication_targets", column)


def widen_skill_layers() -> None:
    replace_check("skills", "ck_skills_layer", f"layer IN ({sql_values(SKILL_LAYERS)})")
    replace_check("skill_versions", "ck_skill_versions_layer", f"layer IN ({sql_values(SKILL_LAYERS)})")


def narrow_skill_layers() -> None:
    replace_check("skill_versions", "ck_skill_versions_layer", f"layer IN ({sql_values(EARLIER_SKILL_LAYERS)})")
    replace_check("skills", "ck_skills_layer", f"layer IN ({sql_values(EARLIER_SKILL_LAYERS)})")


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
            for index, (key, description) in enumerate(SAFETY_PERMISSIONS, start=FIRST_SAFETY_PERMISSION_INDEX)
        ],
    )
    op.execute(INSERT_ADMIN_SAFETY_PERMISSIONS)


def upgrade() -> None:
    create_moderation_events()
    create_safety_reviews()
    create_brand_fonts()
    create_brand_profiles()
    create_scene_media()
    expand_assets()
    expand_renditions()
    expand_jobs()
    expand_publication_targets()
    widen_skill_layers()
    seed_permissions()


def downgrade() -> None:
    op.execute(REFUSE_DOWNGRADE_WITH_PHASE_13_DATA)
    op.execute(DELETE_SAFETY_PERMISSIONS)
    narrow_skill_layers()
    contract_publication_targets()
    contract_jobs()
    contract_renditions()
    contract_assets()
    op.execute(DROP_MODERATION_EVENTS_TRIGGER)
    op.drop_table("scene_media")
    op.drop_table("brand_profiles")
    op.drop_table("brand_fonts")
    op.drop_table("safety_reviews")
    op.drop_table("moderation_events")
