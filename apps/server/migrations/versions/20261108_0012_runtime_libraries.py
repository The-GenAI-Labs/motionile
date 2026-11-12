from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

RUNTIME_ASSET_KINDS = ("lottie", "gltf", "texture", "environment")
IMAGE_CONTENT_TYPES = ("image/png", "image/jpeg", "image/webp")
RUNTIME_PERMISSIONS = (("runtime.assets.manage", "Curate the runtime asset library and its licence records"),)
FIRST_RUNTIME_PERMISSION_INDEX = 32
MAX_TAGS = 12
MAX_TAG_TEXT = MAX_TAGS * 33
INSERT_ADMIN_RUNTIME_PERMISSIONS = (
    "INSERT INTO role_permissions (role_id, permission_id) "
    "SELECT roles.id, permissions.id FROM roles CROSS JOIN permissions "
    "WHERE roles.key = 'admin' AND permissions.key = 'runtime.assets.manage'"
)
DELETE_RUNTIME_PERMISSIONS = "DELETE FROM permissions WHERE key = 'runtime.assets.manage'"


def sql_values(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def timestamps() -> list[sa.Column[datetime]]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def create_runtime_assets() -> None:
    op.create_table(
        "runtime_assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("tags", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.LargeBinary(), nullable=False),
        sa.Column("licence", sa.Text(), nullable=False),
        sa.Column("licence_url", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("attribution_required", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("preview_key", sa.Text(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        *timestamps(),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.CheckConstraint(f"kind IN ({sql_values(RUNTIME_ASSET_KINDS)})", name=op.f("ck_runtime_assets_kind")),
        sa.CheckConstraint(
            "slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND char_length(slug) <= 64", name=op.f("ck_runtime_assets_slug_format")
        ),
        sa.CheckConstraint("char_length(title) BETWEEN 1 AND 120", name=op.f("ck_runtime_assets_title_length")),
        sa.CheckConstraint(
            "char_length(description) BETWEEN 1 AND 500", name=op.f("ck_runtime_assets_description_length")
        ),
        sa.CheckConstraint(
            f"cardinality(tags) <= {MAX_TAGS} AND array_to_string(tags, ' ') ~ '^([a-z0-9]+(-[a-z0-9]+)*( |$))*$' "
            f"AND char_length(array_to_string(tags, ' ')) <= {MAX_TAG_TEXT}",
            name=op.f("ck_runtime_assets_tags_format"),
        ),
        sa.CheckConstraint(
            "char_length(storage_key) BETWEEN 1 AND 512", name=op.f("ck_runtime_assets_storage_key_length")
        ),
        sa.CheckConstraint(
            "(kind = 'lottie' AND content_type = 'application/json') "
            "OR (kind = 'gltf' AND content_type = 'model/gltf-binary') "
            f"OR (kind IN ('texture', 'environment') AND content_type IN ({sql_values(IMAGE_CONTENT_TYPES)}))",
            name=op.f("ck_runtime_assets_content_type_matches_kind"),
        ),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_runtime_assets_size_positive")),
        sa.CheckConstraint("octet_length(sha256) = 32", name=op.f("ck_runtime_assets_sha256_length")),
        sa.CheckConstraint(
            r"char_length(licence) BETWEEN 1 AND 120 AND licence_url ~ '^https://[^\s]+$' "
            "AND char_length(licence_url) <= 2000",
            name=op.f("ck_runtime_assets_licence_recorded"),
        ),
        sa.CheckConstraint(
            r"source_url ~ '^https://[^\s]+$' AND char_length(source_url) <= 2000",
            name=op.f("ck_runtime_assets_source_url_format"),
        ),
        sa.CheckConstraint("char_length(author) BETWEEN 1 AND 120", name=op.f("ck_runtime_assets_author_length")),
        sa.CheckConstraint(
            "preview_key IS NULL OR char_length(preview_key) BETWEEN 1 AND 512",
            name=op.f("ck_runtime_assets_preview_key_length"),
        ),
        sa.CheckConstraint("jsonb_typeof(metadata) = 'object'", name=op.f("ck_runtime_assets_metadata_object")),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_runtime_assets_created_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runtime_assets")),
        sa.UniqueConstraint("slug", name=op.f("uq_runtime_assets_slug")),
    )
    op.create_index(op.f("ix_runtime_assets_created_by"), "runtime_assets", ["created_by"])
    op.create_index(
        op.f("ix_runtime_assets_kind_enabled"),
        "runtime_assets",
        ["kind", "slug"],
        postgresql_where=sa.text("enabled"),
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
            for index, (key, description) in enumerate(RUNTIME_PERMISSIONS, start=FIRST_RUNTIME_PERMISSION_INDEX)
        ],
    )
    op.execute(INSERT_ADMIN_RUNTIME_PERMISSIONS)


def upgrade() -> None:
    create_runtime_assets()
    seed_permissions()


def downgrade() -> None:
    op.execute(DELETE_RUNTIME_PERMISSIONS)
    op.drop_table("runtime_assets")
