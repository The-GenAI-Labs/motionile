from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol
from uuid import UUID

from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm.models import CallContext, LlmUsage
from motionile.engine.ai.llm.outputs import MediaQueryPlan
from motionile.engine.ai.storyboard_v3 import AltText, MediaRequest, MediaRole
from motionile.engine.media.frames import ClipExtraction, FrameSequence
from motionile.engine.media.types import AssetProvenance, LikenessVerdict, MediaSource, SceneAssetRef, ScreenResult
from motionile.engine.media.variants import Still


@dataclass(frozen=True, slots=True)
class OriginalMedia:
    data: bytes = field(repr=False)
    media_type: str


@dataclass(frozen=True, slots=True)
class MediaItem:
    user_id: UUID
    job_id: UUID | None
    scene_id: str
    request_id: str
    role: MediaRole
    alt_text: AltText
    provenance: AssetProvenance
    original: OriginalMedia | None
    stills: Mapping[AspectName, Still]
    sequences: Mapping[AspectName, FrameSequence] = field(default_factory=dict[AspectName, FrameSequence])

    @property
    def is_sequence(self) -> bool:
        return bool(self.sequences)


@dataclass(frozen=True, slots=True)
class StoredMedia:
    asset: SceneAssetRef
    provenance: AssetProvenance


type LikenessSubjectKind = Literal["generation_prompt", "stock_query", "media_request"]


@dataclass(frozen=True, slots=True)
class ScreenSubject:
    role: MediaRole
    source: MediaSource
    request_id: str
    sampled_frames: int = 1


@dataclass(frozen=True, slots=True)
class LikenessRequest:
    text: str = field(repr=False)
    subject: LikenessSubjectKind
    role: MediaRole
    promotional: bool


@dataclass(frozen=True, slots=True)
class QueryRequest:
    media: MediaRequest
    language: str
    video_type: str
    promotional: bool
    palette: tuple[str, ...] = ()
    narration: str | None = field(default=None, repr=False)


class MediaStore(Protocol):
    async def save(self, item: MediaItem) -> SceneAssetRef: ...

    async def existing(self, user_id: UUID, asset_id: UUID) -> StoredMedia | None: ...


class ImageAllowance(Protocol):
    async def take(self, user_id: UUID, job_id: UUID | None) -> bool: ...


class LikenessCheck(Protocol):
    async def check(self, request: LikenessRequest, context: CallContext) -> LikenessVerdict: ...


class QueryWriter(Protocol):
    async def plan(self, request: QueryRequest, context: CallContext) -> MediaQueryPlan: ...


@dataclass(frozen=True, slots=True)
class RankRequest:
    media: MediaRequest
    language: str
    video_type: str
    promotional: bool


class StockRanker(Protocol):
    async def rank(self, request: RankRequest, thumbnails: Sequence[bytes], context: CallContext) -> list[int]: ...


class ImageScreener(Protocol):
    async def screen(self, image: bytes, subject: ScreenSubject, context: CallContext) -> ScreenResult: ...


class ClipExtractor(Protocol):
    async def extract(self, clip: bytes, extraction: ClipExtraction) -> FrameSequence: ...


class MediaUsageLedger(Protocol):
    async def record(self, context: CallContext, usage: LlmUsage) -> None: ...
