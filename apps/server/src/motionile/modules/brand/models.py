from typing import Any, Final
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, SmallInteger, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin
from motionile.engine.brand import TONE_PRESETS

FONT_CATEGORIES: Final = ("sans", "serif", "display", "mono")
FONT_SCRIPTS: Final = ("latin", "devanagari")
FONT_WEIGHTS: Final = (100, 200, 300, 400, 500, 600, 700, 800, 900)
BRAND_PROFILE_OBJECT_COLUMNS: Final = (
    "palette",
    "logo_variants",
    "intro",
    "watermark",
    "caption_style",
    "end_card",
    "pronunciation_sync",
)


def quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


class BrandFont(TimestampMixin, Base):
    __tablename__ = "brand_fonts"
    __table_args__ = (
        CheckConstraint("key ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND char_length(key) <= 64", name="key_format"),
        CheckConstraint("family ~ '^[A-Za-z0-9][A-Za-z0-9 ]{0,79}$'", name="family_format"),
        CheckConstraint(f"category IN ({quoted(FONT_CATEGORIES)})", name="category"),
        CheckConstraint(
            f"cardinality(scripts) >= 1 AND scripts <@ ARRAY[{quoted(FONT_SCRIPTS)}]::text[]", name="scripts_valid"
        ),
        CheckConstraint(
            "cardinality(weights) BETWEEN 1 AND 9 AND weights <@ ARRAY["
            + ", ".join(str(weight) for weight in FONT_WEIGHTS)
            + "]::smallint[]",
            name="weights_valid",
        ),
        CheckConstraint(
            r"char_length(license_name) BETWEEN 1 AND 120 AND license_url ~ '^https://[^\s]+$' "
            "AND char_length(license_url) <= 2000",
            name="license_recorded",
        ),
        CheckConstraint(
            r"upstream_url ~ '^https://[^\s]+$' AND char_length(upstream_url) <= 2000", name="upstream_url_format"
        ),
        CheckConstraint(
            "char_length(source_package) BETWEEN 1 AND 120 AND char_length(source_version) BETWEEN 1 AND 40",
            name="source_recorded",
        ),
        CheckConstraint(
            "reserved_font_name IS NULL OR char_length(reserved_font_name) BETWEEN 1 AND 80",
            name="reserved_font_name_length",
        ),
        CheckConstraint("sort_order >= 0", name="sort_order_non_negative"),
    )

    key: Mapped[str] = mapped_column(primary_key=True)
    family: Mapped[str]
    category: Mapped[str]
    scripts: Mapped[list[str]] = mapped_column(ARRAY(Text()))
    weights: Mapped[list[int]] = mapped_column(ARRAY(SmallInteger()))
    is_variable: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    license_name: Mapped[str]
    license_url: Mapped[str]
    upstream_url: Mapped[str]
    source_package: Mapped[str]
    source_version: Mapped[str]
    reserved_font_name: Mapped[str | None]
    is_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    sort_order: Mapped[int] = mapped_column(SmallInteger, server_default="0")


class BrandProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "brand_profiles"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_brand_profiles_user_id_name"),
        CheckConstraint("char_length(name) BETWEEN 1 AND 80", name="name_length"),
        CheckConstraint("niche IS NULL OR char_length(niche) BETWEEN 1 AND 120", name="niche_length"),
        CheckConstraint("audience IS NULL OR char_length(audience) BETWEEN 1 AND 200", name="audience_length"),
        CheckConstraint(f"tone_preset IN ({quoted(TONE_PRESETS)})", name="tone_preset"),
        CheckConstraint("tone_notes IS NULL OR char_length(tone_notes) BETWEEN 1 AND 500", name="tone_notes_length"),
        CheckConstraint("language ~ '^[a-z]{2,3}(-[A-Z]{2})?$'", name="language_format"),
        *(
            CheckConstraint(f"jsonb_typeof({column}) = 'object'", name=f"{column}_object")
            for column in BRAND_PROFILE_OBJECT_COLUMNS
        ),
        CheckConstraint("cardinality(default_hashtags) <= 30", name="default_hashtags_size"),
        CheckConstraint("cardinality(banned_words) <= 200", name="banned_words_size"),
        CheckConstraint(
            "CASE WHEN jsonb_typeof(pronunciations) = 'array' THEN jsonb_array_length(pronunciations) <= 200 "
            "ELSE false END",
            name="pronunciations_array",
        ),
        Index("ix_brand_profiles_user_id_default", "user_id", unique=True, postgresql_where=text("is_default")),
        Index("ix_brand_profiles_user_id_created_at_id", "user_id", "created_at", "id"),
        Index("ix_brand_profiles_logo_asset_id", "logo_asset_id"),
        Index("ix_brand_profiles_heading_font", "heading_font"),
        Index("ix_brand_profiles_body_font", "body_font"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str]
    is_default: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    niche: Mapped[str | None]
    audience: Mapped[str | None]
    tone_preset: Mapped[str] = mapped_column(server_default=text("'friendly'"))
    tone_notes: Mapped[str | None]
    language: Mapped[str] = mapped_column(server_default=text("'en'"))
    palette: Mapped[dict[str, Any]] = mapped_column(JSONB)
    heading_font: Mapped[str] = mapped_column(ForeignKey("brand_fonts.key", ondelete="RESTRICT"))
    body_font: Mapped[str] = mapped_column(ForeignKey("brand_fonts.key", ondelete="RESTRICT"))
    logo_asset_id: Mapped[UUID | None] = mapped_column(ForeignKey("assets.id", ondelete="SET NULL"))
    logo_variants: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    intro: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    watermark: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    caption_style: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    end_card: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    default_hashtags: Mapped[list[str]] = mapped_column(ARRAY(Text()), server_default=text("'{}'"))
    banned_words: Mapped[list[str]] = mapped_column(ARRAY(Text()), server_default=text("'{}'"))
    pronunciations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    pronunciation_sync: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
