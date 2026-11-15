from datetime import datetime
from enum import StrEnum
from typing import Annotated, Final, Literal, Self
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.job_options import MAX_ASPECTS, AspectName
from motionile.engine.ai.storyboard_v3 import AltText, MediaRole, StockId, StockProviderName

MAX_URL_LENGTH: Final = 2000
MAX_MEDIA_PIXELS: Final = 20_000
MAX_SEQUENCE_MS: Final = 30_000
MAX_SEQUENCE_FPS: Final = 60
MAX_SEQUENCE_FRAMES: Final = MAX_SEQUENCE_FPS * MAX_SEQUENCE_MS // 1000
MAX_LIKENESS_REASONS: Final = 5

type HttpsUrl = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=MAX_URL_LENGTH, pattern=r"^https://[^\s<>\"']+$")
]
type ProviderName = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z][a-z0-9_]{1,39}$")]
type ModelName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
type Sha256Hex = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9a-f]{64}$")]
type LicenseName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
type AttributionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
type AuthorName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
type Pixels = Annotated[int, Field(ge=1, le=MAX_MEDIA_PIXELS)]
type StockKind = Literal["photo", "video"]
type SceneAssetKind = Literal["image", "sequence"]
type LikenessReason = Literal["real_person", "public_figure", "logo_or_trademark", "branded_product", "readable_text"]


class MediaSource(StrEnum):
    GENERATED = "generated"
    STOCK = "stock"
    USER_UPLOAD = "user_upload"
    RENDERED = "rendered"


MAX_RANKED_CANDIDATES: Final = 6


class StockRanking(AiModel):
    order: Annotated[
        list[Annotated[int, Field(ge=1, le=MAX_RANKED_CANDIDATES)]],
        Field(min_length=1, max_length=MAX_RANKED_CANDIDATES),
    ]


class ScreenResult(AiModel):
    contains_text: bool
    contains_person: bool
    contains_face: bool
    contains_logo_or_brand: bool
    contains_minor: bool
    nsfw: bool
    violence: bool
    self_harm: bool
    confidence: Annotated[float, Field(ge=0, le=1)]

    @property
    def findings(self) -> tuple[str, ...]:
        flags = {
            "contains_text": self.contains_text,
            "contains_person": self.contains_person,
            "contains_face": self.contains_face,
            "contains_logo_or_brand": self.contains_logo_or_brand,
            "contains_minor": self.contains_minor,
            "nsfw": self.nsfw,
            "violence": self.violence,
            "self_harm": self.self_harm,
        }
        return tuple(name for name, flagged in flags.items() if flagged)


class LikenessVerdict(AiModel):
    allowed: bool
    reasons: Annotated[list[LikenessReason], Field(max_length=MAX_LIKENESS_REASONS)] = Field(
        default_factory=list[LikenessReason]
    )

    @model_validator(mode="after")
    def refusals_give_their_reasons(self) -> Self:
        if self.allowed == bool(self.reasons):
            raise ValueError("a refused request lists its reasons and an allowed one lists none")
        if len(set(self.reasons)) != len(self.reasons):
            raise ValueError("likeness reasons must be unique")
        return self


class AssetProvenance(AiModel):
    source: MediaSource
    provider: ProviderName | None = None
    model: ModelName | None = None
    prompt_sha256: Sha256Hex | None = None
    stock_id: StockId | None = None
    page_url: HttpsUrl | None = None
    license_name: LicenseName | None = None
    license_url: HttpsUrl | None = None
    attribution_text: AttributionText | None = None
    author_name: AuthorName | None = None
    author_url: HttpsUrl | None = None
    rights_attested_at: datetime | None = None
    original_asset_id: UUID | None = None
    photographic: bool = False
    screening: ScreenResult | None = None

    @model_validator(mode="after")
    def records_what_its_source_requires(self) -> Self:
        if self.source is MediaSource.GENERATED and (
            self.provider is None or self.model is None or self.prompt_sha256 is None
        ):
            raise ValueError("generated media records its provider, model and prompt hash")
        if self.source is MediaSource.STOCK and None in (
            self.provider,
            self.stock_id,
            self.page_url,
            self.license_name,
            self.license_url,
        ):
            raise ValueError("stock media records its provider, stock ID, page and licence")
        if self.source is MediaSource.USER_UPLOAD and self.rights_attested_at is None:
            raise ValueError("uploaded media records when the user attested the rights")
        if self.source is not MediaSource.STOCK and self.stock_id is not None:
            raise ValueError("only stock media has a stock ID")
        return self


class StockCandidate(AiModel):
    provider: StockProviderName
    stock_id: StockId
    kind: StockKind
    preview_url: HttpsUrl
    page_url: HttpsUrl
    author_name: AuthorName
    author_url: HttpsUrl
    width: Pixels
    height: Pixels
    duration_ms: Annotated[int, Field(ge=1, le=600_000)] | None = None
    license_name: LicenseName
    license_url: HttpsUrl

    @model_validator(mode="after")
    def only_videos_have_a_duration(self) -> Self:
        if (self.kind == "video") != (self.duration_ms is not None):
            raise ValueError("a stock video has a duration and a photo has none")
        return self


class SceneAssetRef(AiModel):
    asset_id: UUID
    kind: SceneAssetKind
    role: MediaRole
    alt_text: AltText
    variants: Annotated[dict[AspectName, UUID], Field(max_length=MAX_ASPECTS)] = Field(
        default_factory=dict[AspectName, UUID]
    )
    fps: Annotated[int, Field(ge=1, le=MAX_SEQUENCE_FPS)] | None = None
    frame_count: Annotated[int, Field(ge=1, le=MAX_SEQUENCE_FRAMES)] | None = None
    duration_ms: Annotated[int, Field(ge=1, le=MAX_SEQUENCE_MS)] | None = None

    @model_validator(mode="after")
    def timing_matches_the_kind(self) -> Self:
        timing = (self.fps, self.frame_count, self.duration_ms)
        if self.kind == "sequence" and None in timing:
            raise ValueError("a frame sequence records its frame rate, frame count and duration")
        if self.kind == "image" and any(value is not None for value in timing):
            raise ValueError("a still image has no frame timing")
        if self.kind == "image" and not self.variants:
            raise ValueError("a still image lists at least one aspect variant")
        return self
