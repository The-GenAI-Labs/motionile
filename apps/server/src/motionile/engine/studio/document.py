import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pydantic.alias_generators import to_camel

from motionile.engine.studio.errors import StudioErrorCode, StudioOpError

SCHEMA: Final = "studio-timeline@1"
MAX_TRACKS: Final = 20
MAX_CLIPS: Final = 500
MAX_TIMELINE_MS: Final = 30 * 60 * 1000
MAX_SOURCE_MS: Final = 6 * 60 * 60 * 1000
MIN_CLIP_MS: Final = 50
MAX_FADE_MS: Final = 10_000
MIN_TRANSITION_MS: Final = 100
MAX_TRANSITION_MS: Final = 5_000
MAX_TEXT_CHARS: Final = 500
MAX_NAME_CHARS: Final = 120
MAX_TRACK_NAME_CHARS: Final = 60
MIN_SPEED: Final = 0.25
MAX_SPEED: Final = 4.0
MAX_VOLUME: Final = 2.0
UUID7_PATTERN: Final = r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"

type StudioId = Annotated[str, StringConstraints(pattern=UUID7_PATTERN, min_length=36, max_length=36)]
type TimelineFps = Literal[24, 25, 30, 60]
type AspectName = Literal["16:9", "9:16", "1:1"]
type TrackKind = Literal["video", "overlay", "audio", "caption"]
type ClipKind = Literal["video", "image", "audio", "text", "caption"]
type AssetKind = Literal["video", "image", "audio"]
type AssetSource = Literal["upload", "motionile_job", "stock", "music"]
type TransitionKind = Literal["cut", "crossfade", "fade_black", "slide_left", "zoom"]
type FontName = Literal["sans", "mono", "display"]
type ColorToken = Literal["text", "muted", "accent", "ink", "paper", "brand", "lime", "lilac", "sky", "peach", "sun"]
type TextAlign = Literal["left", "center", "right"]
type TextBackground = Literal["none", "box", "outline"]
type Milliseconds = Annotated[int, Field(ge=0, le=MAX_TIMELINE_MS)]
type SourceMilliseconds = Annotated[int, Field(ge=0, le=MAX_SOURCE_MS)]
type ClipDuration = Annotated[int, Field(ge=MIN_CLIP_MS, le=MAX_TIMELINE_MS)]
type FadeDuration = Annotated[int, Field(ge=0, le=MAX_FADE_MS)]
type Speed = Annotated[float, Field(ge=MIN_SPEED, le=MAX_SPEED, allow_inf_nan=False)]
type Volume = Annotated[float, Field(ge=0.0, le=MAX_VOLUME, allow_inf_nan=False)]
type ProjectName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_NAME_CHARS)]
type TrackName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TRACK_NAME_CHARS)]
type TextContent = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TEXT_CHARS)]

CANVAS_SIZES: Final[Mapping[AspectName, tuple[int, int]]] = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
}
TRACK_CLIP_KINDS: Final[Mapping[TrackKind, frozenset[ClipKind]]] = {
    "video": frozenset({"video", "image", "text"}),
    "overlay": frozenset({"video", "image", "text"}),
    "audio": frozenset({"audio"}),
    "caption": frozenset({"caption"}),
}
ASSET_CLIP_KINDS: Final[Mapping[ClipKind, AssetKind]] = {"video": "video", "image": "image", "audio": "audio"}
TEXT_CLIP_KINDS: Final[frozenset[ClipKind]] = frozenset({"text", "caption"})
TIMED_CLIP_KINDS: Final[frozenset[ClipKind]] = frozenset({"video", "audio"})
VISUAL_CLIP_KINDS: Final[frozenset[ClipKind]] = frozenset({"video", "image", "text", "caption"})
SOUND_CLIP_KINDS: Final[frozenset[ClipKind]] = frozenset({"video", "audio"})
FILTERED_CLIP_KINDS: Final[frozenset[ClipKind]] = frozenset({"video", "image"})


def round_half_up(value: float) -> int:
    return math.floor(value + 0.5)


class StudioModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        extra="forbid",
        frozen=True,
    )


class Transform(StudioModel):
    x: Annotated[float, Field(ge=-1.0, le=2.0, allow_inf_nan=False)] = 0.5
    y: Annotated[float, Field(ge=-1.0, le=2.0, allow_inf_nan=False)] = 0.5
    scale: Annotated[float, Field(ge=0.05, le=4.0, allow_inf_nan=False)] = 1.0
    rotation: Annotated[float, Field(ge=-360.0, le=360.0, allow_inf_nan=False)] = 0.0
    opacity: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)] = 1.0


class Filters(StudioModel):
    brightness: Annotated[float, Field(ge=-1.0, le=1.0, allow_inf_nan=False)] = 0.0
    contrast: Annotated[float, Field(ge=0.0, le=2.0, allow_inf_nan=False)] = 1.0
    saturation: Annotated[float, Field(ge=0.0, le=3.0, allow_inf_nan=False)] = 1.0


class TextStyle(StudioModel):
    content: TextContent
    font: FontName = "sans"
    size: Annotated[int, Field(ge=8, le=400)] = 64
    weight: Annotated[int, Field(ge=100, le=900, multiple_of=100)] = 600
    color: ColorToken = "text"
    align: TextAlign = "center"
    background: TextBackground = "none"


class Transition(StudioModel):
    kind: TransitionKind
    duration_ms: Annotated[int, Field(ge=0, le=MAX_TRANSITION_MS)]

    @model_validator(mode="after")
    def duration_matches_kind(self) -> Self:
        if self.kind == "cut" and self.duration_ms != 0:
            raise ValueError("a cut has no duration")
        if self.kind != "cut" and self.duration_ms < MIN_TRANSITION_MS:
            raise ValueError(f"a transition lasts at least {MIN_TRANSITION_MS} ms")
        return self


class ClipFields(StudioModel):
    asset_id: StudioId | None = None
    kind: ClipKind
    start_ms: Milliseconds
    duration_ms: ClipDuration
    in_ms: SourceMilliseconds = 0
    speed: Speed = 1.0
    volume: Volume = 1.0
    fade_in_ms: FadeDuration = 0
    fade_out_ms: FadeDuration = 0
    transition_in: Transition | None = None
    transform: Transform | None = None
    text: TextStyle | None = None
    filters: Filters | None = None

    @model_validator(mode="after")
    def fields_match_kind(self) -> Self:
        problem = clip_shape_problem(self)
        if problem is not None:
            raise ValueError(problem)
        return self

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms

    @property
    def source_end_ms(self) -> float:
        return self.in_ms + self.duration_ms * self.speed


def clip_shape_problem(clip: ClipFields) -> str | None:  # noqa: PLR0911
    if clip.kind in TEXT_CLIP_KINDS:
        if clip.asset_id is not None:
            return "text and caption clips have no asset"
        if clip.text is None:
            return "text and caption clips need text"
        if clip.in_ms != 0 or clip.speed != 1.0:
            return "text and caption clips have no source offset or speed"
    else:
        if clip.asset_id is None:
            return "this clip needs an asset"
        if clip.text is not None:
            return "only text and caption clips carry text"
    if clip.kind == "image" and (clip.in_ms != 0 or clip.speed != 1.0):
        return "image clips have no source offset or speed"
    if clip.kind == "audio" and clip.transform is not None:
        return "audio clips have no transform"
    if clip.filters is not None and clip.kind not in FILTERED_CLIP_KINDS:
        return "only video and image clips have filters"
    if clip.fade_in_ms + clip.fade_out_ms > clip.duration_ms:
        return "the fades are longer than the clip"
    if clip.transition_in is not None and clip.kind in TEXT_CLIP_KINDS:
        return "text and caption clips have no transitions"
    return None


class Clip(ClipFields):
    id: StudioId


class ClipDraft(ClipFields):
    id: StudioId | None = None


class Track(StudioModel):
    id: StudioId
    kind: TrackKind
    name: TrackName
    muted: bool = False
    locked: bool = False
    hidden: bool = False
    clips: Annotated[list[Clip], Field(max_length=MAX_CLIPS)] = Field(default_factory=list[Clip])


class TimelineDocument(StudioModel):
    schema_: Literal["studio-timeline@1"] = Field(default=SCHEMA, alias="schema")
    name: ProjectName
    fps: TimelineFps = 30
    aspect: AspectName = "16:9"
    width: Annotated[int, Field(ge=1, le=4096)] = 1920
    height: Annotated[int, Field(ge=1, le=4096)] = 1080
    tracks: Annotated[list[Track], Field(max_length=MAX_TRACKS)] = Field(default_factory=list[Track])

    @property
    def duration_ms(self) -> int:
        return max((clip.end_ms for track in self.tracks for clip in track.clips), default=0)

    @property
    def clip_count(self) -> int:
        return sum(len(track.clips) for track in self.tracks)


@dataclass(frozen=True, slots=True)
class AssetFacts:
    id: str
    kind: AssetKind
    duration_ms: int | None
    width: int | None
    height: int | None
    has_audio: bool


type AssetCatalog = Mapping[str, AssetFacts]


def canvas_size(aspect: AspectName) -> tuple[int, int]:
    return CANVAS_SIZES[aspect]


def sorted_clips(clips: Iterable[Clip]) -> list[Clip]:
    return sorted(clips, key=lambda clip: (clip.start_ms, clip.id))


def unique_ids(document: TimelineDocument) -> None:
    seen: set[str] = set()
    for track in document.tracks:
        if track.id in seen:
            raise StudioOpError(StudioErrorCode.DUPLICATE_ID, f"the id {track.id} is used twice")
        seen.add(track.id)
        for clip in track.clips:
            if clip.id in seen:
                raise StudioOpError(StudioErrorCode.DUPLICATE_ID, f"the id {clip.id} is used twice")
            seen.add(clip.id)


def check_limits(document: TimelineDocument) -> None:
    if len(document.tracks) > MAX_TRACKS:
        raise StudioOpError(StudioErrorCode.LIMIT_EXCEEDED, f"a project has at most {MAX_TRACKS} tracks")
    if document.clip_count > MAX_CLIPS:
        raise StudioOpError(StudioErrorCode.LIMIT_EXCEEDED, f"a project has at most {MAX_CLIPS} clips")
    if document.duration_ms > MAX_TIMELINE_MS:
        raise StudioOpError(StudioErrorCode.LIMIT_EXCEEDED, "a timeline lasts at most 30 minutes")
    if (document.width, document.height) != canvas_size(document.aspect):
        raise StudioOpError(StudioErrorCode.INVALID_DOCUMENT, "the canvas size does not match the aspect")


def check_track_order(track: Track) -> None:
    previous: Clip | None = None
    for clip in track.clips:
        if previous is not None:
            if (clip.start_ms, clip.id) < (previous.start_ms, previous.id):
                raise StudioOpError(StudioErrorCode.INVALID_DOCUMENT, "clips are stored in start order")
            if clip.start_ms < previous.end_ms:
                raise StudioOpError(
                    StudioErrorCode.CLIP_OVERLAP, f"clip {clip.id} overlaps clip {previous.id} on track {track.id}"
                )
        previous = clip


def check_clip_against_asset(clip: Clip, assets: AssetCatalog) -> None:
    if clip.asset_id is None:
        return
    asset = assets.get(clip.asset_id)
    if asset is None:
        raise StudioOpError(StudioErrorCode.ASSET_NOT_FOUND, f"asset {clip.asset_id} is not ready in this project")
    if ASSET_CLIP_KINDS.get(clip.kind) != asset.kind:
        raise StudioOpError(StudioErrorCode.CLIP_KIND_MISMATCH, f"a {clip.kind} clip cannot use a {asset.kind} asset")
    if asset.duration_ms is not None and clip.source_end_ms > asset.duration_ms:
        raise StudioOpError(
            StudioErrorCode.SOURCE_RANGE_EXCEEDED, f"clip {clip.id} reads past the end of asset {clip.asset_id}"
        )


def check_track(track: Track, assets: AssetCatalog) -> None:
    allowed = TRACK_CLIP_KINDS[track.kind]
    for clip in track.clips:
        if clip.kind not in allowed:
            raise StudioOpError(
                StudioErrorCode.TRACK_KIND_MISMATCH, f"a {track.kind} track cannot hold a {clip.kind} clip"
            )
        check_clip_against_asset(clip, assets)
    check_track_order(track)
    for index, clip in enumerate(track.clips):
        if clip.transition_in is not None and clip.transition_in.kind != "cut":
            problem = transition_problem(track, index, clip.transition_in, assets)
            if problem is not None:
                raise StudioOpError(problem, f"the transition into clip {clip.id} is not possible")


def transition_problem(  # noqa: PLR0911
    track: Track, index: int, transition: Transition, assets: AssetCatalog
) -> StudioErrorCode | None:
    clip = track.clips[index]
    if clip.kind in TEXT_CLIP_KINDS:
        return StudioErrorCode.TRANSITION_UNSUPPORTED
    if track.kind == "audio" and transition.kind != "crossfade":
        return StudioErrorCode.TRANSITION_UNSUPPORTED
    if index == 0:
        return StudioErrorCode.TRANSITION_NEEDS_NEIGHBOUR
    previous = track.clips[index - 1]
    if previous.end_ms != clip.start_ms or previous.kind in TEXT_CLIP_KINDS:
        return StudioErrorCode.TRANSITION_NEEDS_NEIGHBOUR
    if transition.duration_ms > min(previous.duration_ms, clip.duration_ms):
        return StudioErrorCode.TRANSITION_TOO_LONG
    if not has_tail_handle(previous, transition.duration_ms, assets):
        return StudioErrorCode.TRANSITION_NEEDS_HANDLE
    return None


def has_tail_handle(clip: Clip, extra_ms: int, assets: AssetCatalog) -> bool:
    if clip.asset_id is None:
        return False
    asset = assets.get(clip.asset_id)
    if asset is None:
        return False
    if asset.duration_ms is None:
        return True
    return clip.in_ms + (clip.duration_ms + extra_ms) * clip.speed <= asset.duration_ms


def check_document(document: TimelineDocument, assets: AssetCatalog) -> TimelineDocument:
    check_limits(document)
    unique_ids(document)
    for track in document.tracks:
        check_track(track, assets)
    return document


def load_document(payload: object, assets: AssetCatalog) -> TimelineDocument:
    return check_document(TimelineDocument.model_validate(payload), assets)


def empty_document(name: str, aspect: AspectName, fps: TimelineFps, track_ids: tuple[str, str]) -> TimelineDocument:
    width, height = canvas_size(aspect)
    video_id, audio_id = track_ids
    return TimelineDocument(
        name=name,
        fps=fps,
        aspect=aspect,
        width=width,
        height=height,
        tracks=[
            Track(id=video_id, kind="video", name="Video 1"),
            Track(id=audio_id, kind="audio", name="Audio 1"),
        ],
    )


def referenced_assets(document: TimelineDocument) -> frozenset[str]:
    return frozenset(clip.asset_id for track in document.tracks for clip in track.clips if clip.asset_id is not None)
