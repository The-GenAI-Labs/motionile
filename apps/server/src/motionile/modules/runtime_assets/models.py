from typing import Any, Final
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, CheckConstraint, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin
from motionile.modules.runtime_assets.domain import MAX_TAGS, RUNTIME_ASSET_KINDS

IMAGE_TYPES: Final = ("image/png", "image/jpeg", "image/webp")
MAX_TAG_TEXT: Final = MAX_TAGS * 33


def quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


class RuntimeAsset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "runtime_assets"
    __table_args__ = (
        CheckConstraint(f"kind IN ({quoted(RUNTIME_ASSET_KINDS)})", name="kind"),
        CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND char_length(slug) <= 64", name="slug_format"),
        CheckConstraint("char_length(title) BETWEEN 1 AND 120", name="title_length"),
        CheckConstraint("char_length(description) BETWEEN 1 AND 500", name="description_length"),
        CheckConstraint(
            f"cardinality(tags) <= {MAX_TAGS} AND array_to_string(tags, ' ') ~ '^([a-z0-9]+(-[a-z0-9]+)*( |$))*$' "
            f"AND char_length(array_to_string(tags, ' ')) <= {MAX_TAG_TEXT}",
            name="tags_format",
        ),
        CheckConstraint("char_length(storage_key) BETWEEN 1 AND 512", name="storage_key_length"),
        CheckConstraint(
            "(kind = 'lottie' AND content_type = 'application/json') "
            "OR (kind = 'gltf' AND content_type = 'model/gltf-binary') "
            f"OR (kind IN ('texture', 'environment') AND content_type IN ({quoted(IMAGE_TYPES)}))",
            name="content_type_matches_kind",
        ),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint("octet_length(sha256) = 32", name="sha256_length"),
        CheckConstraint(
            r"char_length(licence) BETWEEN 1 AND 120 AND licence_url ~ '^https://[^\s]+$' "
            "AND char_length(licence_url) <= 2000",
            name="licence_recorded",
        ),
        CheckConstraint(
            r"source_url ~ '^https://[^\s]+$' AND char_length(source_url) <= 2000", name="source_url_format"
        ),
        CheckConstraint("char_length(author) BETWEEN 1 AND 120", name="author_length"),
        CheckConstraint("preview_key IS NULL OR char_length(preview_key) BETWEEN 1 AND 512", name="preview_key_length"),
        CheckConstraint("jsonb_typeof(metadata) = 'object'", name="metadata_object"),
        UniqueConstraint("slug", name="uq_runtime_assets_slug"),
        Index("ix_runtime_assets_created_by", "created_by"),
        Index("ix_runtime_assets_kind_enabled", "kind", "slug", postgresql_where=text("enabled")),
    )

    kind: Mapped[str]
    slug: Mapped[str]
    title: Mapped[str]
    description: Mapped[str]
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text()), server_default=text("'{}'::text[]"))
    storage_key: Mapped[str]
    content_type: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[bytes]
    licence: Mapped[str]
    licence_url: Mapped[str]
    source_url: Mapped[str]
    author: Mapped[str]
    attribution_required: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    preview_key: Mapped[str | None]
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, server_default=text("'{}'::jsonb"))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
