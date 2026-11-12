from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, field_validator, model_validator

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.formats.fields import FormatFields
from motionile.engine.ai.option_types import (
    DEFAULT_VIDEO_TYPE,
    MAX_ASPECTS,
    MAX_DURATION_SECONDS,
    MIN_DURATION_SECONDS,
    SLUG_PATTERN,
    AspectName,
    Slug,
)

LANGUAGE_PATTERN = r"^[a-z]{2,3}(-[A-Z]{2})?$"
SCENE_ID_PATTERN = r"^[a-z][a-z0-9-]{0,31}$"
MAX_SOURCES = 10
MAX_PINNED_SKILLS = 6
PREVIEW_DURATION_SECONDS = 10
PREVIEW_PINNED_SKILLS = 1
MAX_GENERATED_IMAGES_RESERVED = 24

type WebSearchMode = Literal["auto", "on", "off"]
type MediaOption = Literal["auto", "stock_only", "none"]
type LanguageCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=LANGUAGE_PATTERN)]
type SceneIdentifier = Annotated[str, StringConstraints(strip_whitespace=True, pattern=SCENE_ID_PATTERN)]

MEDIA_OPTIONS: Final[tuple[MediaOption, ...]] = ("auto", "stock_only", "none")
DEFAULT_MEDIA_OPTION: Final[MediaOption] = "auto"


class JobStatus(StrEnum):
    QUEUED = "queued"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    HELD = "held"
    VOICING = "voicing"
    GENERATING = "generating"
    VALIDATING = "validating"
    RENDERING = "rendering"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in TERMINAL_JOB_STATUSES


TERMINAL_JOB_STATUSES = frozenset({JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED})


class RevisionRequest(AiModel):
    instructions: Annotated[str, Field(min_length=1, max_length=2000)]
    scene_ids: Annotated[list[SceneIdentifier], Field(max_length=12)] = Field(default_factory=list)


class CustomRender(AiModel):
    auto_repair: bool = False


class JobOptions(AiModel):
    duration_seconds: Annotated[int, Field(ge=MIN_DURATION_SECONDS, le=MAX_DURATION_SECONDS)]
    aspects: Annotated[list[AspectName], Field(min_length=1, max_length=MAX_ASPECTS)]
    style: Slug
    voice_id: UUID
    voice_is_cloned: bool = False
    language: LanguageCode
    review_storyboard: bool = False
    music_track_id: UUID | None = None
    subtitles: bool = True
    burn_in_subtitles: bool = False
    revision: RevisionRequest | None = None
    source_ids: Annotated[list[UUID], Field(max_length=MAX_SOURCES)] = Field(default_factory=list[UUID])
    web_search: WebSearchMode | None = None
    pinned_skill_ids: Annotated[list[UUID], Field(max_length=MAX_PINNED_SKILLS)] = Field(default_factory=list[UUID])
    show_sources_card: bool = False
    preview: bool = False
    custom_render: CustomRender | None = None
    video_type: Slug = DEFAULT_VIDEO_TYPE
    format_fields: FormatFields | None = None
    brand_profile_id: UUID | None = None
    media: MediaOption = DEFAULT_MEDIA_OPTION
    generated_images_reserved: Annotated[int, Field(ge=0, le=MAX_GENERATED_IMAGES_RESERVED)] = 0

    @field_validator("aspects")
    @classmethod
    def aspects_are_unique(cls, value: list[AspectName]) -> list[AspectName]:
        if len(set(value)) != len(value):
            raise ValueError("aspects must be unique")
        return value

    @field_validator("source_ids")
    @classmethod
    def sources_are_unique(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("sourceIds must be unique")
        return value

    @field_validator("pinned_skill_ids")
    @classmethod
    def pins_are_unique(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("pinnedSkillIds must be unique")
        return value

    @model_validator(mode="after")
    def burn_in_needs_subtitles(self) -> "JobOptions":
        if self.burn_in_subtitles and not self.subtitles:
            raise ValueError("burnInSubtitles requires subtitles")
        return self

    @model_validator(mode="after")
    def preview_keeps_its_shape(self) -> "JobOptions":
        if not self.preview:
            return self
        problems = [
            message
            for broken, message in (
                (self.duration_seconds != PREVIEW_DURATION_SECONDS, "a preview lasts 10 seconds"),
                (len(self.aspects) != 1, "a preview uses one aspect"),
                (self.review_storyboard, "a preview skips the storyboard review"),
                (len(self.pinned_skill_ids) != PREVIEW_PINNED_SKILLS, "a preview pins exactly one skill"),
                (self.revision is not None, "a preview is not a revision"),
                (self.generated_images_reserved != 0, "a preview generates no images"),
            )
            if broken
        ]
        if problems:
            raise ValueError("; ".join(problems))
        return self

    @model_validator(mode="after")
    def custom_render_keeps_its_shape(self) -> "JobOptions":
        if self.custom_render is None:
            return self
        problems = [
            message
            for broken, message in (
                (self.preview, "a custom render is not a preview"),
                (self.review_storyboard, "a custom render brings an approved storyboard"),
                (self.revision is not None, "a custom render is not a revision"),
                (bool(self.pinned_skill_ids), "a custom render pins no skills"),
                (self.web_search not in (None, "off"), "a custom render does not search the web"),
                (self.show_sources_card, "a custom render brings its own scenes"),
                (self.generated_images_reserved != 0, "a custom render generates no images"),
                (self.brand_profile_id is not None, "a custom render uses no brand profile"),
                (self.format_fields is not None, "a custom render takes no format fields"),
            )
            if broken
        ]
        if problems:
            raise ValueError("; ".join(problems))
        return self

    @property
    def target_duration_ms(self) -> int:
        return self.duration_seconds * 1000

    def with_changes(self, changes: Mapping[str, object]) -> "JobOptions":
        return type(self).model_validate({**self.model_dump(by_alias=False), **changes})


__all__ = [
    "DEFAULT_MEDIA_OPTION",
    "DEFAULT_VIDEO_TYPE",
    "LANGUAGE_PATTERN",
    "MAX_ASPECTS",
    "MAX_DURATION_SECONDS",
    "MAX_GENERATED_IMAGES_RESERVED",
    "MAX_PINNED_SKILLS",
    "MAX_SOURCES",
    "MEDIA_OPTIONS",
    "MIN_DURATION_SECONDS",
    "PREVIEW_DURATION_SECONDS",
    "PREVIEW_PINNED_SKILLS",
    "SCENE_ID_PATTERN",
    "SLUG_PATTERN",
    "TERMINAL_JOB_STATUSES",
    "AspectName",
    "CustomRender",
    "JobOptions",
    "JobStatus",
    "LanguageCode",
    "MediaOption",
    "RevisionRequest",
    "SceneIdentifier",
    "Slug",
    "WebSearchMode",
]
