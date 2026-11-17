from collections.abc import Callable, Sequence
from typing import Annotated, Final, Literal, Self

from pydantic import Field, ValidationError, model_validator

from motionile.engine.studio.document import (
    MAX_CLIPS,
    MAX_TRACKS,
    MIN_CLIP_MS,
    SOUND_CLIP_KINDS,
    TEXT_CLIP_KINDS,
    TIMED_CLIP_KINDS,
    AspectName,
    AssetCatalog,
    Clip,
    ClipDraft,
    ClipDuration,
    ColorToken,
    FadeDuration,
    Filters,
    FontName,
    Milliseconds,
    ProjectName,
    Speed,
    StudioId,
    StudioModel,
    TextBackground,
    TextContent,
    TextStyle,
    TimelineDocument,
    TimelineFps,
    Track,
    TrackKind,
    TrackName,
    Transform,
    Transition,
    Volume,
    canvas_size,
    check_document,
    round_half_up,
    sorted_clips,
    transition_problem,
)
from motionile.engine.studio.errors import StudioErrorCode, StudioOpError

CAPTION_TRACK_NAME: Final = "Captions"
MAX_CUES: Final = MAX_CLIPS

type ClipIds = Annotated[list[StudioId], Field(min_length=1, max_length=MAX_CLIPS)]
type IdFactory = Callable[[], str]


def require_change(model: StudioModel, ignored: frozenset[str]) -> None:
    if not any(getattr(model, name) is not None for name in type(model).model_fields if name not in ignored):
        raise ValueError("set at least one property")


class AddClipOp(StudioModel):
    op: Literal["add_clip"]
    track_id: StudioId
    clip: ClipDraft


class MoveClipOp(StudioModel):
    op: Literal["move_clip"]
    clip_id: StudioId
    track_id: StudioId | None = None
    start_ms: Milliseconds


class TrimClipOp(StudioModel):
    op: Literal["trim_clip"]
    clip_id: StudioId
    edge: Literal["start", "end"]
    to_ms: Milliseconds


class SplitClipOp(StudioModel):
    op: Literal["split_clip"]
    clip_id: StudioId
    at_ms: Milliseconds
    new_clip_id: StudioId | None = None


class DeleteClipsOp(StudioModel):
    op: Literal["delete_clips"]
    clip_ids: ClipIds


class RippleDeleteOp(StudioModel):
    op: Literal["ripple_delete"]
    clip_ids: ClipIds


class SetClipPropertiesOp(StudioModel):
    op: Literal["set_clip_properties"]
    clip_id: StudioId
    speed: Speed | None = None
    volume: Volume | None = None
    fade_in_ms: FadeDuration | None = None
    fade_out_ms: FadeDuration | None = None
    transform: Transform | None = None
    filters: Filters | None = None
    text: TextStyle | None = None

    @model_validator(mode="after")
    def changes_something(self) -> Self:
        require_change(self, frozenset({"op", "clip_id"}))
        return self


class SetTransitionOp(StudioModel):
    op: Literal["set_transition"]
    clip_id: StudioId
    transition: Transition | None


class NewTrack(StudioModel):
    id: StudioId | None = None
    kind: TrackKind
    name: TrackName


class AddTrackOp(StudioModel):
    op: Literal["add_track"]
    track: NewTrack
    index: Annotated[int, Field(ge=0, le=MAX_TRACKS)] | None = None


class UpdateTrackOp(StudioModel):
    op: Literal["update_track"]
    track_id: StudioId
    name: TrackName | None = None
    muted: bool | None = None
    locked: bool | None = None
    hidden: bool | None = None

    @model_validator(mode="after")
    def changes_something(self) -> Self:
        require_change(self, frozenset({"op", "track_id"}))
        return self


class DeleteTrackOp(StudioModel):
    op: Literal["delete_track"]
    track_id: StudioId


class ReorderTracksOp(StudioModel):
    op: Literal["reorder_tracks"]
    track_ids: Annotated[list[StudioId], Field(min_length=1, max_length=MAX_TRACKS)]


class CaptionTrackStyle(StudioModel):
    font: FontName = "sans"
    size: Annotated[int, Field(ge=8, le=400)] = 48
    weight: Annotated[int, Field(ge=100, le=900, multiple_of=100)] = 600
    color: ColorToken = "text"
    background: TextBackground = "box"
    y: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)] = 0.85


class CaptionCue(StudioModel):
    clip_id: StudioId | None = None
    start_ms: Milliseconds
    duration_ms: ClipDuration
    content: TextContent


class AddCaptionsFromTranscriptOp(StudioModel):
    op: Literal["add_captions_from_transcript"]
    source_clip_id: StudioId
    track_id: StudioId | None = None
    new_track_id: StudioId | None = None
    style: CaptionTrackStyle = Field(default_factory=CaptionTrackStyle)
    cues: Annotated[list[CaptionCue], Field(max_length=MAX_CUES)] | None = None


class SetProjectOp(StudioModel):
    op: Literal["set_project"]
    name: ProjectName | None = None
    aspect: AspectName | None = None
    fps: TimelineFps | None = None

    @model_validator(mode="after")
    def changes_something(self) -> Self:
        require_change(self, frozenset({"op"}))
        return self


class PutClipOp(StudioModel):
    op: Literal["put_clip"]
    track_id: StudioId
    clip: Clip


class DropClipsOp(StudioModel):
    op: Literal["drop_clips"]
    clip_ids: ClipIds


class PutTrackOp(StudioModel):
    op: Literal["put_track"]
    track: Track
    index: Annotated[int, Field(ge=0, le=MAX_TRACKS)]


class DropTrackOp(StudioModel):
    op: Literal["drop_track"]
    track_id: StudioId


type PublicOp = (
    AddClipOp
    | MoveClipOp
    | TrimClipOp
    | SplitClipOp
    | DeleteClipsOp
    | RippleDeleteOp
    | SetClipPropertiesOp
    | SetTransitionOp
    | AddTrackOp
    | UpdateTrackOp
    | DeleteTrackOp
    | ReorderTracksOp
    | AddCaptionsFromTranscriptOp
    | SetProjectOp
)
type InternalOp = PutClipOp | DropClipsOp | PutTrackOp | DropTrackOp
type AnyOp = PublicOp | InternalOp
type StudioOp = Annotated[PublicOp, Field(discriminator="op")]
type StoredOp = Annotated[AnyOp, Field(discriminator="op")]

PUBLIC_OP_NAMES: Final = (
    "add_clip",
    "move_clip",
    "trim_clip",
    "split_clip",
    "delete_clips",
    "ripple_delete",
    "set_clip_properties",
    "set_transition",
    "add_track",
    "update_track",
    "delete_track",
    "reorder_tracks",
    "add_captions_from_transcript",
    "set_project",
)


class OpBatch(StudioModel):
    ops: Annotated[list[StudioOp], Field(min_length=1, max_length=200)]


class StoredBatch(StudioModel):
    ops: Annotated[list[StoredOp], Field(max_length=2_000)]


def missing_id() -> StudioOpError:
    return StudioOpError(StudioErrorCode.INVALID_DOCUMENT, "new items need an id before they are applied")


def locate_track(document: TimelineDocument, track_id: str) -> int:
    for index, track in enumerate(document.tracks):
        if track.id == track_id:
            return index
    raise StudioOpError(StudioErrorCode.TRACK_NOT_FOUND, f"track {track_id} does not exist")


def locate_clip(document: TimelineDocument, clip_id: str) -> tuple[int, Clip]:
    for index, track in enumerate(document.tracks):
        for clip in track.clips:
            if clip.id == clip_id:
                return index, clip
    raise StudioOpError(StudioErrorCode.CLIP_NOT_FOUND, f"clip {clip_id} does not exist")


def unlocked(track: Track) -> Track:
    if track.locked:
        raise StudioOpError(StudioErrorCode.TRACK_LOCKED, f"track {track.id} is locked")
    return track


def with_tracks(document: TimelineDocument, tracks: Sequence[Track]) -> TimelineDocument:
    return document.model_copy(update={"tracks": list(tracks)})


def replaced(document: TimelineDocument, index: int, track: Track) -> TimelineDocument:
    tracks = list(document.tracks)
    tracks[index] = track
    return with_tracks(document, tracks)


def with_clips(track: Track, clips: Sequence[Clip]) -> Track:
    return track.model_copy(update={"clips": sorted_clips(clips)})


def without_clip(track: Track, clip_id: str) -> Track:
    return with_clips(track, [clip for clip in track.clips if clip.id != clip_id])


def with_clip(track: Track, clip: Clip) -> Track:
    return with_clips(track, [*[item for item in track.clips if item.id != clip.id], clip])


def changed_clip(clip: Clip, **changes: object) -> Clip:
    return clip.model_copy(update=changes)


def clamped_fades(fade_in: int, fade_out: int, duration: int) -> tuple[int, int]:
    first = min(fade_in, duration)
    return first, min(fade_out, duration - first)


def built_clip(draft: ClipDraft) -> Clip:
    if draft.id is None:
        raise missing_id()
    return Clip.model_validate(draft.model_dump())


def add_clip(document: TimelineDocument, op: AddClipOp) -> TimelineDocument:
    index = locate_track(document, op.track_id)
    track = unlocked(document.tracks[index])
    return replaced(document, index, with_clip(track, built_clip(op.clip)))


def move_clip(document: TimelineDocument, op: MoveClipOp) -> TimelineDocument:
    source_index, clip = locate_clip(document, op.clip_id)
    unlocked(document.tracks[source_index])
    target_index = source_index if op.track_id is None else locate_track(document, op.track_id)
    unlocked(document.tracks[target_index])
    moved = changed_clip(clip, start_ms=op.start_ms)
    if target_index != source_index or moved.start_ms != clip.start_ms:
        moved = changed_clip(moved, transition_in=None)
    document = replaced(document, source_index, without_clip(document.tracks[source_index], clip.id))
    return replaced(document, target_index, with_clip(document.tracks[target_index], moved))


def source_shift(clip: Clip, timeline_ms: int) -> int:
    if clip.kind not in TIMED_CLIP_KINDS:
        return 0
    return round_half_up(timeline_ms * clip.speed)


def trim_clip(document: TimelineDocument, op: TrimClipOp) -> TimelineDocument:
    index, clip = locate_clip(document, op.clip_id)
    track = unlocked(document.tracks[index])
    if op.edge == "start":
        if op.to_ms > clip.end_ms - MIN_CLIP_MS:
            raise StudioOpError(StudioErrorCode.TRIM_OUT_OF_RANGE, "the clip would become too short")
        in_ms = clip.in_ms + source_shift(clip, op.to_ms - clip.start_ms)
        if in_ms < 0:
            raise StudioOpError(StudioErrorCode.TRIM_OUT_OF_RANGE, "the clip cannot start before its source")
        duration = clip.end_ms - op.to_ms
        fade_in, fade_out = clamped_fades(clip.fade_in_ms, clip.fade_out_ms, duration)
        trimmed = changed_clip(
            clip,
            start_ms=op.to_ms,
            in_ms=in_ms,
            duration_ms=duration,
            fade_in_ms=fade_in,
            fade_out_ms=fade_out,
            transition_in=None if op.to_ms != clip.start_ms else clip.transition_in,
        )
    else:
        duration = op.to_ms - clip.start_ms
        if duration < MIN_CLIP_MS:
            raise StudioOpError(StudioErrorCode.TRIM_OUT_OF_RANGE, "the clip would become too short")
        fade_in, fade_out = clamped_fades(clip.fade_in_ms, clip.fade_out_ms, duration)
        trimmed = changed_clip(clip, duration_ms=duration, fade_in_ms=fade_in, fade_out_ms=fade_out)
    return replaced(document, index, with_clip(track, trimmed))


def split_clip(document: TimelineDocument, op: SplitClipOp) -> TimelineDocument:
    if op.new_clip_id is None:
        raise missing_id()
    index, clip = locate_clip(document, op.clip_id)
    track = unlocked(document.tracks[index])
    left_ms = op.at_ms - clip.start_ms
    right_ms = clip.end_ms - op.at_ms
    if left_ms < MIN_CLIP_MS or right_ms < MIN_CLIP_MS:
        raise StudioOpError(StudioErrorCode.SPLIT_OUT_OF_RANGE, "split inside the clip, away from its edges")
    left_fade_in, _ = clamped_fades(clip.fade_in_ms, 0, left_ms)
    _, right_fade_out = clamped_fades(0, clip.fade_out_ms, right_ms)
    left = changed_clip(clip, duration_ms=left_ms, fade_in_ms=left_fade_in, fade_out_ms=0)
    right = changed_clip(
        clip,
        id=op.new_clip_id,
        start_ms=op.at_ms,
        duration_ms=right_ms,
        in_ms=clip.in_ms + source_shift(clip, left_ms),
        fade_in_ms=0,
        fade_out_ms=right_fade_out,
        transition_in=None,
    )
    return replaced(
        document, index, with_clips(track, [*[item for item in track.clips if item.id != clip.id], left, right])
    )


def unique(ids: Sequence[str]) -> list[str]:
    if len(set(ids)) != len(ids):
        raise StudioOpError(StudioErrorCode.DUPLICATE_ID, "each clip may be listed once")
    return list(ids)


def delete_clips(document: TimelineDocument, op: DeleteClipsOp) -> TimelineDocument:
    for clip_id in unique(op.clip_ids):
        index, _ = locate_clip(document, clip_id)
        track = unlocked(document.tracks[index])
        document = replaced(document, index, without_clip(track, clip_id))
    return document


def rippled(track: Track, removed: Sequence[Clip]) -> Track:
    kept: list[Clip] = []
    removed_ids = {clip.id for clip in removed}
    for clip in track.clips:
        if clip.id in removed_ids:
            continue
        shift = sum(item.duration_ms for item in removed if item.end_ms <= clip.start_ms)
        kept.append(clip if shift == 0 else changed_clip(clip, start_ms=clip.start_ms - shift))
    return with_clips(track, kept)


def ripple_delete(document: TimelineDocument, op: RippleDeleteOp) -> TimelineDocument:
    by_track: dict[int, list[Clip]] = {}
    for clip_id in unique(op.clip_ids):
        index, clip = locate_clip(document, clip_id)
        unlocked(document.tracks[index])
        by_track.setdefault(index, []).append(clip)
    for index, removed in sorted(by_track.items()):
        document = replaced(document, index, rippled(document.tracks[index], removed))
    return document


def property_changes(clip: Clip, op: SetClipPropertiesOp) -> dict[str, object]:  # noqa: PLR0912
    changes: dict[str, object] = {}
    if op.speed is not None:
        if clip.kind not in TIMED_CLIP_KINDS:
            raise StudioOpError(StudioErrorCode.PROPERTY_NOT_APPLICABLE, "only video and audio clips have a speed")
        changes["speed"] = op.speed
    if op.volume is not None:
        if clip.kind not in SOUND_CLIP_KINDS:
            raise StudioOpError(StudioErrorCode.PROPERTY_NOT_APPLICABLE, "only video and audio clips have a volume")
        changes["volume"] = op.volume
    if op.transform is not None:
        if clip.kind == "audio":
            raise StudioOpError(StudioErrorCode.PROPERTY_NOT_APPLICABLE, "audio clips have no transform")
        changes["transform"] = op.transform
    if op.filters is not None:
        if clip.kind not in {"video", "image"}:
            raise StudioOpError(StudioErrorCode.PROPERTY_NOT_APPLICABLE, "only video and image clips have filters")
        changes["filters"] = op.filters
    if op.text is not None:
        if clip.kind not in TEXT_CLIP_KINDS:
            raise StudioOpError(StudioErrorCode.PROPERTY_NOT_APPLICABLE, "only text and caption clips carry text")
        changes["text"] = op.text
    if op.fade_in_ms is not None:
        changes["fade_in_ms"] = op.fade_in_ms
    if op.fade_out_ms is not None:
        changes["fade_out_ms"] = op.fade_out_ms
    fade_in = op.fade_in_ms if op.fade_in_ms is not None else clip.fade_in_ms
    fade_out = op.fade_out_ms if op.fade_out_ms is not None else clip.fade_out_ms
    if fade_in + fade_out > clip.duration_ms:
        raise StudioOpError(StudioErrorCode.FADE_TOO_LONG, "the fades are longer than the clip")
    return changes


def set_clip_properties(document: TimelineDocument, op: SetClipPropertiesOp) -> TimelineDocument:
    index, clip = locate_clip(document, op.clip_id)
    track = unlocked(document.tracks[index])
    return replaced(document, index, with_clip(track, changed_clip(clip, **property_changes(clip, op))))


def set_transition(document: TimelineDocument, op: SetTransitionOp, assets: AssetCatalog) -> TimelineDocument:
    index, clip = locate_clip(document, op.clip_id)
    track = unlocked(document.tracks[index])
    transition = op.transition if op.transition is not None and op.transition.kind != "cut" else None
    if transition is not None:
        position = next(position for position, item in enumerate(track.clips) if item.id == clip.id)
        problem = transition_problem(track, position, transition, assets)
        if problem is not None:
            raise StudioOpError(problem, f"the transition into clip {clip.id} is not possible")
    return replaced(document, index, with_clip(track, changed_clip(clip, transition_in=transition)))


def add_track(document: TimelineDocument, op: AddTrackOp) -> TimelineDocument:
    if op.track.id is None:
        raise missing_id()
    if len(document.tracks) >= MAX_TRACKS:
        raise StudioOpError(StudioErrorCode.LIMIT_EXCEEDED, f"a project has at most {MAX_TRACKS} tracks")
    track = Track(id=op.track.id, kind=op.track.kind, name=op.track.name)
    tracks = list(document.tracks)
    tracks.insert(len(tracks) if op.index is None else min(op.index, len(tracks)), track)
    return with_tracks(document, tracks)


def update_track(document: TimelineDocument, op: UpdateTrackOp) -> TimelineDocument:
    index = locate_track(document, op.track_id)
    changes = {
        name: value
        for name, value in (("name", op.name), ("muted", op.muted), ("locked", op.locked), ("hidden", op.hidden))
        if value is not None
    }
    return replaced(document, index, document.tracks[index].model_copy(update=changes))


def delete_track(document: TimelineDocument, op: DeleteTrackOp) -> TimelineDocument:
    index = locate_track(document, op.track_id)
    unlocked(document.tracks[index])
    return with_tracks(document, [track for position, track in enumerate(document.tracks) if position != index])


def reorder_tracks(document: TimelineDocument, op: ReorderTracksOp) -> TimelineDocument:
    by_id = {track.id: track for track in document.tracks}
    if len(op.track_ids) != len(by_id) or set(op.track_ids) != set(by_id):
        raise StudioOpError(StudioErrorCode.INVALID_TRACK_ORDER, "list every track exactly once")
    return with_tracks(document, [by_id[track_id] for track_id in op.track_ids])


def caption_clip(cue: CaptionCue, style: CaptionTrackStyle) -> Clip:
    if cue.clip_id is None:
        raise missing_id()
    return Clip(
        id=cue.clip_id,
        kind="caption",
        start_ms=cue.start_ms,
        duration_ms=cue.duration_ms,
        text=TextStyle(
            content=cue.content,
            font=style.font,
            size=style.size,
            weight=style.weight,
            color=style.color,
            align="center",
            background=style.background,
        ),
        transform=Transform(x=0.5, y=style.y),
    )


def add_captions(document: TimelineDocument, op: AddCaptionsFromTranscriptOp) -> TimelineDocument:
    if op.cues is None:
        raise StudioOpError(StudioErrorCode.TRANSCRIPT_UNRESOLVED, "the captions have not been resolved")
    locate_clip(document, op.source_clip_id)
    if op.track_id is not None:
        index = locate_track(document, op.track_id)
        track = unlocked(document.tracks[index])
        if track.kind != "caption":
            raise StudioOpError(StudioErrorCode.TRACK_KIND_MISMATCH, "captions go on a caption track")
    else:
        if op.new_track_id is None:
            raise missing_id()
        document = add_track(
            document,
            AddTrackOp(
                op="add_track", track=NewTrack(id=op.new_track_id, kind="caption", name=CAPTION_TRACK_NAME), index=0
            ),
        )
        index = 0
        track = document.tracks[0]
    clips = [caption_clip(cue, op.style) for cue in op.cues]
    return replaced(document, index, with_clips(track, [*track.clips, *clips]))


def set_project(document: TimelineDocument, op: SetProjectOp) -> TimelineDocument:
    changes: dict[str, object] = {}
    if op.name is not None:
        changes["name"] = op.name
    if op.fps is not None:
        changes["fps"] = op.fps
    if op.aspect is not None:
        width, height = canvas_size(op.aspect)
        changes |= {"aspect": op.aspect, "width": width, "height": height}
    return document.model_copy(update=changes)


def put_clip(document: TimelineDocument, op: PutClipOp) -> TimelineDocument:
    target = locate_track(document, op.track_id)
    tracks = [without_clip(track, op.clip.id) for track in document.tracks]
    tracks[target] = with_clip(tracks[target], op.clip)
    return with_tracks(document, tracks)


def drop_clips(document: TimelineDocument, op: DropClipsOp) -> TimelineDocument:
    dropped = set(op.clip_ids)
    return with_tracks(
        document,
        [with_clips(track, [clip for clip in track.clips if clip.id not in dropped]) for track in document.tracks],
    )


def put_track(document: TimelineDocument, op: PutTrackOp) -> TimelineDocument:
    tracks = [track for track in document.tracks if track.id != op.track.id]
    tracks.insert(min(op.index, len(tracks)), op.track)
    return with_tracks(document, tracks)


def drop_track(document: TimelineDocument, op: DropTrackOp) -> TimelineDocument:
    return with_tracks(document, [track for track in document.tracks if track.id != op.track_id])


def apply_one(document: TimelineDocument, op: AnyOp, assets: AssetCatalog) -> TimelineDocument:  # noqa: PLR0911, PLR0912
    match op:
        case AddClipOp():
            return add_clip(document, op)
        case MoveClipOp():
            return move_clip(document, op)
        case TrimClipOp():
            return trim_clip(document, op)
        case SplitClipOp():
            return split_clip(document, op)
        case DeleteClipsOp():
            return delete_clips(document, op)
        case RippleDeleteOp():
            return ripple_delete(document, op)
        case SetClipPropertiesOp():
            return set_clip_properties(document, op)
        case SetTransitionOp():
            return set_transition(document, op, assets)
        case AddTrackOp():
            return add_track(document, op)
        case UpdateTrackOp():
            return update_track(document, op)
        case DeleteTrackOp():
            return delete_track(document, op)
        case ReorderTracksOp():
            return reorder_tracks(document, op)
        case AddCaptionsFromTranscriptOp():
            return add_captions(document, op)
        case SetProjectOp():
            return set_project(document, op)
        case PutClipOp():
            return put_clip(document, op)
        case DropClipsOp():
            return drop_clips(document, op)
        case PutTrackOp():
            return put_track(document, op)
        case DropTrackOp():
            return drop_track(document, op)


def settled_track(track: Track, assets: AssetCatalog) -> Track:
    clips: list[Clip] = []
    for position, clip in enumerate(track.clips):
        transition = clip.transition_in
        keep = transition is not None and transition_problem(track, position, transition, assets) is None
        clips.append(clip if keep or transition is None else changed_clip(clip, transition_in=None))
    return track.model_copy(update={"clips": clips})


def settled(document: TimelineDocument, assets: AssetCatalog) -> TimelineDocument:
    tracks = [settled_track(track, assets) for track in document.tracks]
    try:
        validated = TimelineDocument.model_validate(with_tracks(document, tracks).model_dump())
    except ValidationError as error:
        raise StudioOpError(StudioErrorCode.INVALID_DOCUMENT, "the edit leaves the timeline invalid") from error
    return check_document(validated, assets)


def apply_batch(
    document: TimelineDocument, ops: Sequence[AnyOp], assets: AssetCatalog, *, validate_each: bool = True
) -> TimelineDocument:
    current = document
    for index, op in enumerate(ops):
        try:
            current = apply_one(current, op, assets)
            if validate_each:
                current = settled(current, assets)
        except StudioOpError as error:
            raise error.at(index) from None
    if not validate_each:
        current = settled(current, assets)
    return current


def op_texts(ops: Sequence[AnyOp]) -> list[str]:
    texts: list[str] = []
    for op in ops:
        match op:
            case AddClipOp() if op.clip.text is not None:
                texts.append(op.clip.text.content)
            case SetClipPropertiesOp() if op.text is not None:
                texts.append(op.text.content)
            case SetProjectOp() if op.name is not None:
                texts.append(op.name)
            case AddTrackOp():
                texts.append(op.track.name)
            case UpdateTrackOp() if op.name is not None:
                texts.append(op.name)
            case AddCaptionsFromTranscriptOp() if op.cues is not None:
                texts.extend(cue.content for cue in op.cues)
            case _:
                pass
    return texts


def apply(document: TimelineDocument, op: AnyOp, assets: AssetCatalog) -> TimelineDocument:
    return apply_batch(document, [op], assets)


def assign_ids(op: AnyOp, new_id: IdFactory) -> AnyOp:
    match op:
        case AddClipOp() if op.clip.id is None:
            return op.model_copy(update={"clip": op.clip.model_copy(update={"id": new_id()})})
        case SplitClipOp() if op.new_clip_id is None:
            return op.model_copy(update={"new_clip_id": new_id()})
        case AddTrackOp() if op.track.id is None:
            return op.model_copy(update={"track": op.track.model_copy(update={"id": new_id()})})
        case AddCaptionsFromTranscriptOp():
            track = op.new_track_id if op.track_id is not None or op.new_track_id is not None else new_id()
            cues = (
                None
                if op.cues is None
                else [
                    cue if cue.clip_id is not None else cue.model_copy(update={"clip_id": new_id()}) for cue in op.cues
                ]
            )
            return op.model_copy(update={"new_track_id": track, "cues": cues})
        case _:
            return op


def clip_index(document: TimelineDocument) -> dict[str, tuple[str, Clip]]:
    return {clip.id: (track.id, clip) for track in document.tracks for clip in track.clips}


def track_properties(track: Track) -> tuple[str, bool, bool, bool]:
    return track.name, track.muted, track.locked, track.hidden


def inverse_ops(before: TimelineDocument, after: TimelineDocument) -> list[AnyOp]:
    before_tracks = {track.id: (index, track) for index, track in enumerate(before.tracks)}
    after_tracks = {track.id: track for track in after.tracks}
    before_clips = clip_index(before)
    after_clips = clip_index(after)
    ops: list[AnyOp] = []
    dropped = sorted(
        clip_id
        for clip_id, (track_id, _) in after_clips.items()
        if track_id in before_tracks and (clip_id not in before_clips or before_clips[clip_id][0] not in after_tracks)
    )
    if dropped:
        ops.append(DropClipsOp(op="drop_clips", clip_ids=dropped))
    ops.extend(
        DropTrackOp(op="drop_track", track_id=track.id) for track in after.tracks if track.id not in before_tracks
    )
    for track_id, (index, track) in sorted(before_tracks.items(), key=lambda item: item[1][0]):
        if track_id not in after_tracks:
            ops.append(PutTrackOp(op="put_track", track=track, index=index))
    for track_id, (_, track) in before_tracks.items():
        current = after_tracks.get(track_id)
        if current is not None and track_properties(current) != track_properties(track):
            ops.append(
                UpdateTrackOp(
                    op="update_track",
                    track_id=track_id,
                    name=track.name,
                    muted=track.muted,
                    locked=track.locked,
                    hidden=track.hidden,
                )
            )
    for clip_id, (track_id, clip) in before_clips.items():
        if track_id not in after_tracks:
            continue
        if after_clips.get(clip_id) != (track_id, clip):
            ops.append(PutClipOp(op="put_clip", track_id=track_id, clip=clip))
    if (before.name, before.aspect, before.fps) != (after.name, after.aspect, after.fps):
        ops.append(SetProjectOp(op="set_project", name=before.name, aspect=before.aspect, fps=before.fps))
    order = [track.id for track in before.tracks]
    if order and track_order_after(after, ops) != order:
        ops.append(ReorderTracksOp(op="reorder_tracks", track_ids=order))
    return ops


def track_order_after(document: TimelineDocument, ops: Sequence[AnyOp]) -> list[str]:
    current = document
    for op in ops:
        current = apply_one(current, op, {})
    return [track.id for track in current.tracks]
