from datetime import datetime
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from motionile.core.schemas import ResponseModel, StrictModel
from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.storyboard import MAX_SCENES
from motionile.engine.ai.storyboard_v3 import MAX_MEDIA_REQUESTS_PER_SCENE, MediaRole, StockId, StockProviderName
from motionile.engine.media.types import SceneAssetKind, StockKind

type StockOrientationParam = Literal["landscape", "portrait", "square"]
type SceneMediaStatus = Literal["pending", "ready", "fallback", "removed"]
type SceneMediaSource = Literal["generated", "stock", "user_upload"]
type MediaUsageKind = Literal["generated_image", "stock_search"]
type StockSearchText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]

MAX_MEDIA_CREDITS: Final = MAX_SCENES * MAX_MEDIA_REQUESTS_PER_SCENE


class StockSearchQuery(StrictModel):
    q: StockSearchText
    kind: StockKind = "photo"
    orientation: StockOrientationParam = "landscape"
    page: int = Field(default=1, ge=1, le=20)


class StockResolveRequest(StrictModel):
    provider: StockProviderName
    stock_id: StockId
    kind: StockKind = "photo"


class AttributionLinkView(ResponseModel):
    provider: StockProviderName
    text: str
    url: str


class StockItemView(ResponseModel):
    provider: StockProviderName
    stock_id: str
    kind: StockKind
    preview_url: str = Field(description="Provider preview for display in search results only; never stored")
    page_url: str
    author_name: str
    author_url: str
    width: int
    height: int
    duration_ms: int | None = None
    license_name: str
    license_url: str
    attribution: str


class StockSearchResult(ResponseModel):
    items: list[StockItemView]
    attribution_links: list[AttributionLinkView]


class StockResolveResponse(ResponseModel):
    item: StockItemView
    attribution_links: list[AttributionLinkView]


class SceneUploadView(ResponseModel):
    asset_id: UUID = Field(description="Use as mediaRequests[].selection.assetId with kind upload")
    kind: SceneAssetKind
    width: int
    height: int
    variants: dict[AspectName, UUID]
    preview_url: str


class SceneMediaCredit(ResponseModel):
    source: SceneMediaSource
    provider: str | None = None
    attribution: str | None = None
    author_name: str | None = None
    author_url: str | None = None
    page_url: str | None = None
    license_name: str | None = None
    license_url: str | None = None


class MediaCreditView(ResponseModel):
    provider: str
    generated: bool = Field(description="True for AI-generated scene media, which has no author or licence")
    author_name: str | None
    author_url: str | None = Field(description="An https URL or null")
    page_url: str | None = Field(description="An https URL or null")
    license_name: str | None
    license_url: str | None = Field(description="An https URL or null")


type MediaCreditList = Annotated[list[MediaCreditView], Field(max_length=MAX_MEDIA_CREDITS)]


class SceneMediaView(ResponseModel):
    id: UUID
    scene_id: str
    position: int
    request_id: str
    role: MediaRole
    status: SceneMediaStatus
    source: SceneMediaSource | None = None
    kind: SceneAssetKind | None = None
    asset_id: UUID | None = None
    preview_url: str | None = None
    failure_code: str | None = None
    ai_generated: bool = False
    credit: SceneMediaCredit | None = None


class JobMediaView(ResponseModel):
    items: list[SceneMediaView]
    credits: list[str] = Field(description="Stock credits to show on the job page, share page and descriptions")
    attribution_links: list[AttributionLinkView]


class MediaUsageQuery(StrictModel):
    days: int = Field(default=30, ge=1, le=90)


class MediaUsageRow(ResponseModel):
    provider: str
    kind: MediaUsageKind
    count: int
    cost_micros_usd: int


class MediaUsageView(ResponseModel):
    since: datetime
    rows: list[MediaUsageRow]
    generated_images: int
    stock_searches: int
    cost_micros_usd: int
