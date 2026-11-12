from enum import StrEnum
from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import Field, StringConstraints, field_validator, model_validator

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.job_options import (
    MAX_ASPECTS,
    MAX_DURATION_SECONDS,
    MIN_DURATION_SECONDS,
    AspectName,
    LanguageCode,
    SceneIdentifier,
    Slug,
)
from motionile.engine.ai.storyboard import MAX_SCENES, MIN_SCENES, AudienceLevel, StoryboardScene

STORYBOARD_V3_VERSION: Final[Literal[3]] = 3
MAX_MEDIA_REQUESTS_PER_SCENE: Final = 3
MAX_CLAIMS: Final = 40
MAX_CLAIM_SCENES: Final = 12

type MediaRole = Literal["background", "illustration", "photo", "b-roll", "icon"]
type MediaSelectionKind = Literal["auto", "stock", "upload", "none", "regenerate"]
type StockProviderName = Literal["pexels", "pixabay"]
type MediaDescription = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
type MediaMood = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
type AltText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
type StockId = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9_-]{1,64}$")]
type ClaimText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
type ClaimSourceRef = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
type StoryboardTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
type StoryboardSummary = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]

MEDIA_ROLES: Final[tuple[MediaRole, ...]] = ("background", "illustration", "photo", "b-roll", "icon")


class MediaSelection(AiModel):
    kind: MediaSelectionKind = "auto"
    provider: StockProviderName | None = None
    stock_id: StockId | None = None
    asset_id: UUID | None = None
    description_override: MediaDescription | None = None

    @model_validator(mode="after")
    def references_match_the_kind(self) -> Self:
        stock_reference = self.provider is not None or self.stock_id is not None
        if self.kind == "stock" and (self.provider is None or self.stock_id is None):
            raise ValueError("a stock selection names its provider and stock ID")
        if self.kind != "stock" and stock_reference:
            raise ValueError("only a stock selection names a provider or stock ID")
        if (self.kind == "upload") != (self.asset_id is not None):
            raise ValueError("an upload selection, and only an upload selection, names an asset")
        if self.description_override is not None and self.kind not in {"auto", "regenerate"}:
            raise ValueError("a description override applies only to generated or automatic media")
        return self


class MediaRequest(AiModel):
    id: SceneIdentifier
    role: MediaRole
    description: MediaDescription
    mood: MediaMood | None = None
    aspects: Annotated[list[AspectName], Field(min_length=1, max_length=MAX_ASPECTS)]
    alt_text: AltText
    selection: MediaSelection = Field(default_factory=MediaSelection)

    @field_validator("aspects")
    @classmethod
    def aspects_are_unique(cls, value: list[AspectName]) -> list[AspectName]:
        if len(set(value)) != len(value):
            raise ValueError("media request aspects must be unique")
        return value


class ClaimSource(StrEnum):
    USER_INPUT = "user_input"
    KNOWLEDGE_CHUNK = "knowledge_chunk"
    WEB_SOURCE = "web_source"


class Claim(AiModel):
    id: SceneIdentifier
    text: ClaimText
    source: ClaimSource
    source_ref: ClaimSourceRef | None = None
    scene_ids: Annotated[list[SceneIdentifier], Field(min_length=1, max_length=MAX_CLAIM_SCENES)]

    @model_validator(mode="after")
    def cited_sources_name_their_reference(self) -> Self:
        if self.source is not ClaimSource.USER_INPUT and self.source_ref is None:
            raise ValueError("a claim from a knowledge chunk or a web source names its reference")
        if len(set(self.scene_ids)) != len(self.scene_ids):
            raise ValueError("claim scene IDs must be unique")
        return self


class SceneV3(StoryboardScene):
    media_requests: Annotated[list[MediaRequest], Field(max_length=MAX_MEDIA_REQUESTS_PER_SCENE)] = Field(
        default_factory=list[MediaRequest]
    )

    @field_validator("media_requests")
    @classmethod
    def request_ids_are_unique(cls, value: list[MediaRequest]) -> list[MediaRequest]:
        identifiers = [request.id for request in value]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("media request IDs must be unique within a scene")
        return value


class StoryboardV3(AiModel):
    version: Literal[3]
    title: StoryboardTitle
    summary: StoryboardSummary
    audience_level: AudienceLevel
    language: LanguageCode
    target_duration_ms: Annotated[int, Field(ge=MIN_DURATION_SECONDS * 1000, le=MAX_DURATION_SECONDS * 1000)]
    aspects: Annotated[list[AspectName], Field(min_length=1, max_length=MAX_ASPECTS)]
    style_skill: Slug
    video_type: Slug
    brand_profile_id: UUID | None = None
    claims: Annotated[list[Claim], Field(max_length=MAX_CLAIMS)] = Field(default_factory=list[Claim])
    scenes: Annotated[list[SceneV3], Field(min_length=MIN_SCENES, max_length=MAX_SCENES)]

    @field_validator("aspects")
    @classmethod
    def aspects_are_unique(cls, value: list[AspectName]) -> list[AspectName]:
        if len(set(value)) != len(value):
            raise ValueError("aspects must be unique")
        return value

    @model_validator(mode="after")
    def scenes_are_ordered_and_unique(self) -> Self:
        identifiers = [scene.id for scene in self.scenes]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("scene IDs must be unique")
        if [scene.position for scene in self.scenes] != list(range(len(self.scenes))):
            raise ValueError("scene positions must be 0..n-1 in order")
        return self

    @model_validator(mode="after")
    def claims_and_media_reference_this_storyboard(self) -> Self:
        claim_ids = [claim.id for claim in self.claims]
        if len(set(claim_ids)) != len(claim_ids):
            raise ValueError("claim IDs must be unique")
        scene_ids = {scene.id for scene in self.scenes}
        for claim in self.claims:
            unknown = [scene_id for scene_id in claim.scene_ids if scene_id not in scene_ids]
            if unknown:
                raise ValueError(f"claim {claim.id} names unknown scenes: {', '.join(unknown)}")
        aspects = set(self.aspects)
        for scene in self.scenes:
            for request in scene.media_requests:
                if not set(request.aspects) <= aspects:
                    raise ValueError(f"media request {request.id} asks for an aspect the storyboard does not render")
        return self

    @property
    def scene_total_ms(self) -> int:
        return sum(scene.target_duration_ms for scene in self.scenes)

    @property
    def planned_scenes(self) -> list[SceneV3]:
        return [scene for scene in self.scenes if not scene.is_sources_card]

    @property
    def planned_total_ms(self) -> int:
        return sum(scene.target_duration_ms for scene in self.planned_scenes)

    @property
    def cited_chunk_ids(self) -> list[UUID]:
        return list(dict.fromkeys(chunk_id for scene in self.scenes for chunk_id in scene.citations))

    @property
    def media_requests(self) -> list[tuple[str, MediaRequest]]:
        return [(scene.id, request) for scene in self.scenes for request in scene.media_requests]

    @property
    def media_request_count(self) -> int:
        return sum(len(scene.media_requests) for scene in self.scenes)
