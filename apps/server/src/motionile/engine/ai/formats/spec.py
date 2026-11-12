import itertools
from collections.abc import Mapping
from typing import Annotated, Final, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.option_types import (
    DEFAULT_VIDEO_TYPE,
    MAX_ASPECTS,
    MAX_DURATION_SECONDS,
    MIN_DURATION_SECONDS,
    AspectName,
    Slug,
)

FORMAT_SLUGS: Final[tuple[str, ...]] = (
    "educational-explainer",
    "product-demo",
    "feature-highlight",
    "promo-ad",
    "announcement-launch",
    "tutorial-how-to",
    "tips-listicle",
    "data-story",
    "changelog-recap",
    "event-invite",
    "quote-card",
)
MAX_DURATION_PRESETS: Final = 6
MIN_HOOK_WINDOW_MS: Final = 500
MAX_HOOK_WINDOW_MS: Final = 5_000
MAX_FORMAT_MEDIA_REQUESTS: Final = 24
MAX_FORMAT_TITLE_LENGTH: Final = 64
MAX_FORMAT_DESCRIPTION_LENGTH: Final = 1024
THUMBNAIL_DIRECTORY: Final = "/images/formats"
FORMAT_METADATA_KEY: Final = "format"
FORMAT_BASE_KEY: Final = "base"

type FieldsKind = Literal["none", "product", "event", "data_table", "quotes"]
type DurationPreset = Annotated[int, Field(ge=MIN_DURATION_SECONDS, le=MAX_DURATION_SECONDS)]
type HookWindow = Annotated[int, Field(ge=MIN_HOOK_WINDOW_MS, le=MAX_HOOK_WINDOW_MS)]
type MediaRequestCap = Annotated[int, Field(ge=0, le=MAX_FORMAT_MEDIA_REQUESTS)]
type FormatTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_FORMAT_TITLE_LENGTH)
]
type FormatDescription = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_FORMAT_DESCRIPTION_LENGTH)
]

FIELDS_KINDS: Final[tuple[FieldsKind, ...]] = ("none", "product", "event", "data_table", "quotes")
CLAIM_BOUND_FIELDS: Final[frozenset[FieldsKind]] = frozenset({"data_table", "quotes"})


def presets_increase(value: list[int]) -> list[int]:
    if any(later <= earlier for earlier, later in itertools.pairwise(value)):
        raise ValueError("duration presets must be strictly increasing")
    return value


def aspects_unique(value: list[AspectName]) -> list[AspectName]:
    if len(set(value)) != len(value):
        raise ValueError("default aspects must be unique")
    return value


class FormatMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    duration_presets: Annotated[list[DurationPreset], Field(min_length=1, max_length=MAX_DURATION_PRESETS)]
    default_aspects: Annotated[list[AspectName], Field(min_length=1, max_length=MAX_ASPECTS)]
    fields_kind: FieldsKind
    promotional: bool
    max_media_requests: MediaRequestCap
    hook_window_ms: HookWindow | None = None
    single_cta: bool = False
    numbered_steps: bool = False

    @field_validator("duration_presets")
    @classmethod
    def presets_are_increasing(cls, value: list[int]) -> list[int]:
        return presets_increase(value)

    @field_validator("default_aspects")
    @classmethod
    def aspects_are_unique(cls, value: list[AspectName]) -> list[AspectName]:
        return aspects_unique(value)


class FormatSpec(AiModel):
    slug: Slug
    title: FormatTitle
    description: FormatDescription
    duration_presets_s: Annotated[tuple[DurationPreset, ...], Field(min_length=1, max_length=MAX_DURATION_PRESETS)]
    default_aspects: Annotated[tuple[AspectName, ...], Field(min_length=1, max_length=MAX_ASPECTS)]
    fields_kind: FieldsKind
    promotional: bool
    hook_window_ms: HookWindow | None = None
    single_cta: bool = False
    numbered_steps: bool = False
    max_media_requests: MediaRequestCap
    example_thumbnail: Annotated[str, StringConstraints(pattern=r"^/images/formats/[a-z0-9-]{1,64}\.webp$")]

    @model_validator(mode="after")
    def presets_and_aspects_are_ordered(self) -> Self:
        presets_increase(list(self.duration_presets_s))
        aspects_unique(list(self.default_aspects))
        return self

    @property
    def min_duration_s(self) -> int:
        return self.duration_presets_s[0]

    @property
    def max_duration_s(self) -> int:
        return self.duration_presets_s[-1]

    @property
    def claims_enforced(self) -> bool:
        return self.promotional or self.fields_kind in CLAIM_BOUND_FIELDS

    @property
    def has_fields(self) -> bool:
        return self.fields_kind != "none"

    def allows_duration(self, seconds: int) -> bool:
        return self.min_duration_s <= seconds <= self.max_duration_s


def thumbnail_path(slug: str) -> str:
    return f"{THUMBNAIL_DIRECTORY}/{slug}.webp"


def spec_from_metadata(slug: str, title: str, description: str, metadata: FormatMetadata) -> FormatSpec:
    return FormatSpec(
        slug=slug,
        title=title,
        description=description,
        duration_presets_s=tuple(metadata.duration_presets),
        default_aspects=tuple(metadata.default_aspects),
        fields_kind=metadata.fields_kind,
        promotional=metadata.promotional,
        hook_window_ms=metadata.hook_window_ms,
        single_cta=metadata.single_cta,
        numbered_steps=metadata.numbered_steps,
        max_media_requests=metadata.max_media_requests,
        example_thumbnail=thumbnail_path(slug),
    )


def is_format_slug(value: object) -> bool:
    return isinstance(value, str) and value in FORMAT_SLUGS


def user_format_base(value: object) -> str | None:
    if not isinstance(value, Mapping):
        return None
    entries = cast("Mapping[object, object]", value)
    if set(entries) != {FORMAT_BASE_KEY}:
        return None
    base = entries[FORMAT_BASE_KEY]
    return base if isinstance(base, str) and is_format_slug(base) else None


def format_base_of(frontmatter: Mapping[str, object]) -> str | None:
    metadata = frontmatter.get("metadata")
    if not isinstance(metadata, Mapping):
        return None
    return user_format_base(cast("Mapping[str, object]", metadata).get(FORMAT_METADATA_KEY))


__all__ = [
    "CLAIM_BOUND_FIELDS",
    "DEFAULT_VIDEO_TYPE",
    "FIELDS_KINDS",
    "FORMAT_BASE_KEY",
    "FORMAT_METADATA_KEY",
    "FORMAT_SLUGS",
    "MAX_FORMAT_DESCRIPTION_LENGTH",
    "MAX_FORMAT_TITLE_LENGTH",
    "FieldsKind",
    "FormatMetadata",
    "FormatSpec",
    "format_base_of",
    "is_format_slug",
    "spec_from_metadata",
    "thumbnail_path",
    "user_format_base",
]
