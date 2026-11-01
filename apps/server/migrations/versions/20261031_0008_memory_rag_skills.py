import re
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from motionile.core.config import get_settings

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

EMBEDDING_DIMENSIONS = get_settings().ai.embedding_dimensions
MINIMUM_PGVECTOR_VERSION = (0, 8, 0)
SKILL_LAYERS = "('style', 'visual', 'domain')"
BASE_ASSET_KINDS = "'video', 'audio', 'image', 'subtitle', 'thumbnail', 'voice_sample', 'skill_file', 'avatar', 'html'"
BACKFILL_VERSION_LAYERS = (
    "UPDATE skill_versions SET layer = COALESCE("
    "jsonb_extract_path_text(frontmatter, 'metadata', 'layer'), "
    "jsonb_extract_path_text(frontmatter, 'metadata', 'motionile', 'layer')) WHERE layer IS NULL"
)
BACKFILL_SKILL_LAYERS_FROM_CURRENT = (
    "UPDATE skills SET layer = skill_versions.layer FROM skill_versions "
    "WHERE skills.current_version_id = skill_versions.id AND skills.layer IS NULL"
)
BACKFILL_SKILL_LAYERS_FROM_LATEST = (
    "UPDATE skills SET layer = ("
    "SELECT skill_versions.layer FROM skill_versions WHERE skill_versions.skill_id = skills.id "
    "ORDER BY skill_versions.version DESC LIMIT 1) WHERE skills.layer IS NULL"
)


def timestamps() -> list[sa.Column[datetime]]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def created_at() -> sa.Column[datetime]:
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def require_pgvector() -> None:
    installed = (
        op.get_bind()
        .execute(sa.text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
        .scalar_one_or_none()
    )
    if installed is None:
        raise RuntimeError("The vector extension is not installed")
    numbers = [int(part) for part in re.findall(r"\d+", installed)[:3]]
    parsed = tuple(numbers + [0] * (3 - len(numbers)))
    if parsed < MINIMUM_PGVECTOR_VERSION:
        minimum = ".".join(str(part) for part in MINIMUM_PGVECTOR_VERSION)
        raise RuntimeError(
            f"pgvector {minimum} or newer is required for filtered iterative index scans, found {installed}"
        )


def hnsw_index(name: str, table: str) -> None:
    op.create_index(
        op.f(name),
        table,
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def create_memories() -> None:
    op.create_table(
        "memories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=True),
        sa.Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        *timestamps(),
        sa.CheckConstraint("kind IN ('preference', 'fact', 'episodic')", name=op.f("ck_memories_kind")),
        sa.CheckConstraint("status IN ('proposed', 'active', 'rejected')", name=op.f("ck_memories_status")),
        sa.CheckConstraint("source IN ('user', 'job', 'feedback', 'import')", name=op.f("ck_memories_source")),
        sa.CheckConstraint("char_length(content) BETWEEN 1 AND 500", name=op.f("ck_memories_content_length")),
        sa.CheckConstraint(
            "source_ref IS NULL OR char_length(source_ref) BETWEEN 1 AND 128",
            name=op.f("ck_memories_source_ref_length"),
        ),
        sa.CheckConstraint("(embedding IS NULL) = (model IS NULL)", name=op.f("ck_memories_embedding_has_model")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_memories_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memories")),
    )
    op.create_index(op.f("ix_memories_user_id_status_created_at"), "memories", ["user_id", "status", "created_at"])
    hnsw_index("ix_memories_embedding", "memories")


def create_rag_sources() -> None:
    op.create_table(
        "rag_sources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("uri", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("content_sha256", sa.LargeBinary(), nullable=True),
        sa.Column("asset_id", sa.Uuid(), nullable=True),
        sa.Column("content_type", sa.Text(), nullable=True),
        sa.Column("byte_size", sa.BigInteger(), nullable=True),
        sa.Column("chunk_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("token_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        *timestamps(),
        sa.CheckConstraint("kind IN ('url', 'document', 'web')", name=op.f("ck_rag_sources_kind")),
        sa.CheckConstraint("status IN ('pending', 'ingesting', 'ready', 'failed')", name=op.f("ck_rag_sources_status")),
        sa.CheckConstraint(
            "(kind = 'url' AND uri IS NOT NULL) "
            "OR (kind = 'document' AND asset_id IS NOT NULL) "
            "OR (kind = 'web' AND uri IS NOT NULL AND job_id IS NOT NULL)",
            name=op.f("ck_rag_sources_shape"),
        ),
        sa.CheckConstraint("(kind = 'web') = (job_id IS NOT NULL)", name=op.f("ck_rag_sources_web_has_job")),
        sa.CheckConstraint("kind <> 'web' OR expires_at IS NOT NULL", name=op.f("ck_rag_sources_web_expires")),
        sa.CheckConstraint(
            "content_sha256 IS NULL OR octet_length(content_sha256) = 32",
            name=op.f("ck_rag_sources_content_sha256_length"),
        ),
        sa.CheckConstraint("uri IS NULL OR char_length(uri) <= 2048", name=op.f("ck_rag_sources_uri_length")),
        sa.CheckConstraint(
            "title IS NULL OR char_length(title) BETWEEN 1 AND 500", name=op.f("ck_rag_sources_title_length")
        ),
        sa.CheckConstraint(
            "content_type IS NULL OR char_length(content_type) <= 255", name=op.f("ck_rag_sources_content_type_length")
        ),
        sa.CheckConstraint("byte_size IS NULL OR byte_size >= 0", name=op.f("ck_rag_sources_byte_size_non_negative")),
        sa.CheckConstraint("chunk_count >= 0", name=op.f("ck_rag_sources_chunk_count_non_negative")),
        sa.CheckConstraint("token_count >= 0", name=op.f("ck_rag_sources_token_count_non_negative")),
        sa.CheckConstraint(
            "error_code IS NULL OR error_code ~ '^[a-z][a-z0-9_]{1,59}$'", name=op.f("ck_rag_sources_error_code_format")
        ),
        sa.CheckConstraint("error IS NULL OR char_length(error) <= 2000", name=op.f("ck_rag_sources_error_length")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_rag_sources_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name=op.f("fk_rag_sources_job_id_jobs"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["asset_id"], ["assets.id"], name=op.f("fk_rag_sources_asset_id_assets"), ondelete="NO ACTION"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rag_sources")),
        sa.UniqueConstraint("id", "user_id", name=op.f("uq_rag_sources_id_user_id")),
    )
    op.create_index(op.f("ix_rag_sources_user_id_created_at"), "rag_sources", ["user_id", "created_at"])
    op.create_index(op.f("ix_rag_sources_asset_id"), "rag_sources", ["asset_id"])
    op.create_index(op.f("ix_rag_sources_job_id"), "rag_sources", ["job_id"])
    op.create_index(
        op.f("ix_rag_sources_user_id_content_sha256"),
        "rag_sources",
        ["user_id", "content_sha256"],
        unique=True,
        postgresql_where=sa.text("job_id IS NULL AND content_sha256 IS NOT NULL"),
    )
    op.create_index(
        op.f("ix_rag_sources_user_id_uri"),
        "rag_sources",
        ["user_id", "uri"],
        unique=True,
        postgresql_where=sa.text("kind = 'url'"),
    )
    op.create_index(
        op.f("ix_rag_sources_expires_at"),
        "rag_sources",
        ["expires_at"],
        postgresql_where=sa.text("expires_at IS NOT NULL"),
    )


def create_rag_chunks() -> None:
    op.create_table(
        "rag_chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("heading", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("flagged", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column(
            "content_tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('simple', content)", persisted=True),
            nullable=False,
        ),
        *timestamps(),
        sa.CheckConstraint("position >= 0", name=op.f("ck_rag_chunks_position_non_negative")),
        sa.CheckConstraint("token_count > 0", name=op.f("ck_rag_chunks_token_count_positive")),
        sa.CheckConstraint("char_length(content) BETWEEN 1 AND 20000", name=op.f("ck_rag_chunks_content_length")),
        sa.CheckConstraint(
            "heading IS NULL OR char_length(heading) BETWEEN 1 AND 500", name=op.f("ck_rag_chunks_heading_length")
        ),
        sa.ForeignKeyConstraint(
            ["source_id", "user_id"],
            ["rag_sources.id", "rag_sources.user_id"],
            name=op.f("fk_rag_chunks_source_id_user_id_rag_sources"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_rag_chunks_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rag_chunks")),
        sa.UniqueConstraint("source_id", "position", name=op.f("uq_rag_chunks_source_id_position")),
    )
    op.create_index(op.f("ix_rag_chunks_user_id"), "rag_chunks", ["user_id"])
    op.create_index(op.f("ix_rag_chunks_content_tsv"), "rag_chunks", ["content_tsv"], postgresql_using="gin")
    hnsw_index("ix_rag_chunks_embedding", "rag_chunks")


def create_job_feedback() -> None:
    op.create_table(
        "job_feedback",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("tags", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        *timestamps(),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name=op.f("ck_job_feedback_rating")),
        sa.CheckConstraint("cardinality(tags) <= 8", name=op.f("ck_job_feedback_tags_size")),
        sa.CheckConstraint(
            "comment IS NULL OR char_length(comment) <= 1000", name=op.f("ck_job_feedback_comment_length")
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name=op.f("fk_job_feedback_job_id_jobs"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_job_feedback_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_feedback")),
        sa.UniqueConstraint("job_id", "user_id", name=op.f("uq_job_feedback_job_id_user_id")),
    )
    op.create_index(op.f("ix_job_feedback_user_id"), "job_feedback", ["user_id"])
    op.create_index(op.f("ix_job_feedback_created_at"), "job_feedback", ["created_at"])


def create_job_memories() -> None:
    op.create_table(
        "job_memories",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("memory_id", sa.Uuid(), nullable=False),
        created_at(),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name=op.f("fk_job_memories_job_id_jobs"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["memory_id"], ["memories.id"], name=op.f("fk_job_memories_memory_id_memories"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("job_id", "memory_id", name=op.f("pk_job_memories")),
    )
    op.create_index(op.f("ix_job_memories_memory_id"), "job_memories", ["memory_id"])


def create_job_sources() -> None:
    op.create_table(
        "job_sources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("uri", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        *timestamps(),
        sa.CheckConstraint("kind IN ('url', 'document', 'web')", name=op.f("ck_job_sources_kind")),
        sa.CheckConstraint("position >= 0", name=op.f("ck_job_sources_position_non_negative")),
        sa.CheckConstraint("char_length(title) <= 500", name=op.f("ck_job_sources_title_length")),
        sa.CheckConstraint("uri IS NULL OR char_length(uri) <= 2048", name=op.f("ck_job_sources_uri_length")),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name=op.f("fk_job_sources_job_id_jobs"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_id"], ["rag_sources.id"], name=op.f("fk_job_sources_source_id_rag_sources"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_sources")),
        sa.UniqueConstraint("job_id", "position", name=op.f("uq_job_sources_job_id_position")),
    )
    op.create_index(op.f("ix_job_sources_source_id"), "job_sources", ["source_id"])


def create_job_skills() -> None:
    op.create_table(
        "job_skills",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("skill_version_id", sa.Uuid(), nullable=False),
        sa.Column("selection", sa.Text(), nullable=False),
        created_at(),
        sa.CheckConstraint("selection IN ('pinned', 'routed')", name=op.f("ck_job_skills_selection")),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name=op.f("fk_job_skills_job_id_jobs"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["skill_version_id"],
            ["skill_versions.id"],
            name=op.f("fk_job_skills_skill_version_id_skill_versions"),
            ondelete="NO ACTION",
        ),
        sa.PrimaryKeyConstraint("job_id", "skill_version_id", name=op.f("pk_job_skills")),
    )
    op.create_index(op.f("ix_job_skills_skill_version_id"), "job_skills", ["skill_version_id"])


def expand_assets() -> None:
    op.drop_constraint(op.f("ck_assets_kind"), "assets", type_="check")
    op.create_check_constraint(op.f("ck_assets_kind"), "assets", f"kind IN ({BASE_ASSET_KINDS}, 'knowledge_document')")


def contract_assets() -> None:
    op.execute("DELETE FROM assets WHERE kind = 'knowledge_document'")
    op.drop_constraint(op.f("ck_assets_kind"), "assets", type_="check")
    op.create_check_constraint(op.f("ck_assets_kind"), "assets", f"kind IN ({BASE_ASSET_KINDS})")


def expand_user_preferences() -> None:
    op.add_column(
        "user_preferences", sa.Column("memory_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False)
    )
    op.add_column("user_preferences", sa.Column("web_search_default", sa.Text(), server_default="auto", nullable=False))
    op.create_check_constraint(
        op.f("ck_user_preferences_web_search_default"),
        "user_preferences",
        "web_search_default IN ('auto', 'on', 'off')",
    )


def expand_skill_versions() -> None:
    op.add_column("skill_versions", sa.Column("layer", sa.Text(), nullable=True))
    op.execute(BACKFILL_VERSION_LAYERS)
    op.alter_column("skill_versions", "layer", nullable=False)
    op.add_column("skill_versions", sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("skill_versions", sa.Column("override_reason", sa.Text(), nullable=True))
    op.add_column("skill_versions", sa.Column("overridden_by", sa.Uuid(), nullable=True))
    op.add_column(
        "skill_versions",
        sa.Column(
            "warnings", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
    )
    op.create_foreign_key(
        op.f("fk_skill_versions_overridden_by_users"),
        "skill_versions",
        "users",
        ["overridden_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_skill_versions_overridden_by"), "skill_versions", ["overridden_by"])
    op.create_check_constraint(op.f("ck_skill_versions_layer"), "skill_versions", f"layer IN {SKILL_LAYERS}")
    op.create_check_constraint(
        op.f("ck_skill_versions_override_reason_length"),
        "skill_versions",
        "override_reason IS NULL OR char_length(override_reason) BETWEEN 1 AND 1000",
    )
    op.create_check_constraint(
        op.f("ck_skill_versions_override_has_reason"),
        "skill_versions",
        "overridden_by IS NULL OR override_reason IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_skill_versions_override_only_when_passed"),
        "skill_versions",
        "override_reason IS NULL OR scan_status = 'passed'",
    )
    op.create_check_constraint(
        op.f("ck_skill_versions_warnings_array"), "skill_versions", "jsonb_typeof(warnings) = 'array'"
    )


def expand_skills() -> None:
    op.add_column("skills", sa.Column("layer", sa.Text(), nullable=True))
    op.execute(BACKFILL_SKILL_LAYERS_FROM_CURRENT)
    op.execute(BACKFILL_SKILL_LAYERS_FROM_LATEST)
    op.alter_column("skills", "layer", nullable=False)
    op.create_check_constraint(op.f("ck_skills_layer"), "skills", f"layer IN {SKILL_LAYERS}")


def contract_skills() -> None:
    op.drop_constraint(op.f("ck_skills_layer"), "skills", type_="check")
    op.drop_column("skills", "layer")


def contract_skill_versions() -> None:
    for name in (
        "ck_skill_versions_warnings_array",
        "ck_skill_versions_override_only_when_passed",
        "ck_skill_versions_override_has_reason",
        "ck_skill_versions_override_reason_length",
        "ck_skill_versions_layer",
    ):
        op.drop_constraint(op.f(name), "skill_versions", type_="check")
    op.drop_index(op.f("ix_skill_versions_overridden_by"), table_name="skill_versions")
    op.drop_constraint(op.f("fk_skill_versions_overridden_by_users"), "skill_versions", type_="foreignkey")
    for column in ("warnings", "overridden_by", "override_reason", "activated_at", "layer"):
        op.drop_column("skill_versions", column)


def contract_user_preferences() -> None:
    op.drop_constraint(op.f("ck_user_preferences_web_search_default"), "user_preferences", type_="check")
    op.drop_column("user_preferences", "web_search_default")
    op.drop_column("user_preferences", "memory_enabled")


def upgrade() -> None:
    require_pgvector()
    create_memories()
    expand_assets()
    create_rag_sources()
    create_rag_chunks()
    create_job_feedback()
    create_job_memories()
    create_job_sources()
    create_job_skills()
    expand_user_preferences()
    expand_skill_versions()
    expand_skills()


def downgrade() -> None:
    contract_skills()
    contract_skill_versions()
    contract_user_preferences()
    op.drop_table("job_skills")
    op.drop_table("job_sources")
    op.drop_table("job_memories")
    op.drop_table("job_feedback")
    op.drop_table("rag_chunks")
    op.drop_table("rag_sources")
    op.drop_table("memories")
    contract_assets()
