import pytest
from pydantic import TypeAdapter, ValidationError

from motionile.engine.audio.models import WordTiming
from motionile.engine.studio import (
    MAX_TRACKS,
    AssetFacts,
    Clip,
    StudioErrorCode,
    StudioOp,
    StudioOpError,
    TimelineDocument,
    Track,
    Transition,
    apply,
    apply_batch,
    assign_ids,
    check_document,
    empty_document,
    load_document,
)
from motionile.engine.studio.document import round_half_up
from motionile.engine.studio.ops import AddCaptionsFromTranscriptOp, AddClipOp, AddTrackOp, NewTrack, SplitClipOp
from motionile.engine.studio.prepare import PLACEHOLDER, prepare_edit

OPS = TypeAdapter(list[StudioOp])
VIDEO_TRACK = "018f0000-0000-7000-8000-000000000001"
AUDIO_TRACK = "018f0000-0000-7000-8000-000000000002"
VID = "018f0000-0000-7000-8000-000000000010"
CLIP = "018f0000-0000-7000-8000-000000000020"
ASSETS = {VID: AssetFacts(VID, "video", 10_000, 1280, 720, True)}


class Counter:
    def __init__(self) -> None:
        self.value = 0x100

    def __call__(self) -> str:
        self.value += 1
        return f"018f0000-0000-7000-8000-{self.value:012x}"


def document() -> TimelineDocument:
    return empty_document("Demo", "16:9", 30, (VIDEO_TRACK, AUDIO_TRACK))


def one_clip() -> TimelineDocument:
    op = OPS.validate_python(
        [
            {
                "op": "add_clip",
                "trackId": VIDEO_TRACK,
                "clip": {"id": CLIP, "assetId": VID, "kind": "video", "startMs": 0, "durationMs": 4000},
            }
        ]
    )
    return apply_batch(document(), op, ASSETS)


def test_rounding_is_half_up_like_the_web_port() -> None:
    assert round_half_up(0.5) == 1
    assert round_half_up(1.5) == 2
    assert round_half_up(2.5) == 3
    assert round_half_up(-0.5) == 0


def test_a_new_project_has_one_video_and_one_audio_track() -> None:
    created = document()

    assert [track.kind for track in created.tracks] == ["video", "audio"]
    assert (created.width, created.height) == (1920, 1080)
    assert created.duration_ms == 0


def test_text_clips_cannot_reference_an_asset() -> None:
    with pytest.raises(ValidationError):
        Clip.model_validate(
            {"id": CLIP, "assetId": VID, "kind": "text", "startMs": 0, "durationMs": 1000, "text": {"content": "x"}}
        )


def test_a_cut_has_no_duration_and_a_transition_has_one() -> None:
    with pytest.raises(ValidationError):
        Transition(kind="cut", duration_ms=200)
    with pytest.raises(ValidationError):
        Transition(kind="crossfade", duration_ms=50)
    assert Transition(kind="cut", duration_ms=0).duration_ms == 0


def test_unknown_operation_fields_are_refused() -> None:
    with pytest.raises(ValidationError):
        OPS.validate_python([{"op": "move_clip", "clipId": CLIP, "startMs": 0, "extra": 1}])


def test_the_track_limit_is_enforced() -> None:
    counter = Counter()
    current = document()
    for _ in range(MAX_TRACKS - len(current.tracks)):
        current = apply(
            current, AddTrackOp(op="add_track", track=NewTrack(id=counter(), kind="overlay", name="x")), ASSETS
        )

    with pytest.raises(StudioOpError) as raised:
        apply(current, AddTrackOp(op="add_track", track=NewTrack(id=counter(), kind="overlay", name="x")), ASSETS)

    assert raised.value.code is StudioErrorCode.LIMIT_EXCEEDED


def test_duplicate_ids_are_refused_on_load() -> None:
    payload = document().model_dump(mode="json")
    payload["tracks"][1]["id"] = VIDEO_TRACK

    with pytest.raises(StudioOpError) as raised:
        load_document(payload, ASSETS)

    assert raised.value.code is StudioErrorCode.DUPLICATE_ID


def test_a_missing_asset_is_refused_on_load() -> None:
    with pytest.raises(StudioOpError) as raised:
        check_document(one_clip(), {})

    assert raised.value.code is StudioErrorCode.ASSET_NOT_FOUND


def test_the_canvas_must_match_the_aspect() -> None:
    broken = document().model_copy(update={"width": 1080})

    with pytest.raises(StudioOpError) as raised:
        check_document(broken, ASSETS)

    assert raised.value.code is StudioErrorCode.INVALID_DOCUMENT


def test_the_timeline_cannot_exceed_thirty_minutes() -> None:
    long_asset = {VID: AssetFacts(VID, "video", 3_600_000, 1280, 720, True)}
    ops = OPS.validate_python(
        [
            {
                "op": "add_clip",
                "trackId": VIDEO_TRACK,
                "clip": {"id": CLIP, "assetId": VID, "kind": "video", "startMs": 1_000_000, "durationMs": 900_000},
            }
        ]
    )

    with pytest.raises(StudioOpError) as raised:
        apply_batch(document(), ops, long_asset)

    assert raised.value.code is StudioErrorCode.LIMIT_EXCEEDED


def test_missing_ids_are_assigned_before_applying() -> None:
    counter = Counter()
    draft = OPS.validate_python(
        [
            {
                "op": "add_clip",
                "trackId": VIDEO_TRACK,
                "clip": {"assetId": VID, "kind": "video", "startMs": 0, "durationMs": 1000},
            },
            {"op": "split_clip", "clipId": CLIP, "atMs": 500},
            {"op": "add_track", "track": {"kind": "overlay", "name": "Titles"}},
        ]
    )

    assigned = [assign_ids(op, counter) for op in draft]

    assert isinstance(assigned[0], AddClipOp)
    assert assigned[0].clip.id is not None
    assert isinstance(assigned[1], SplitClipOp)
    assert assigned[1].new_clip_id is not None
    assert isinstance(assigned[2], AddTrackOp)
    assert assigned[2].track.id is not None


def test_applying_an_op_without_an_id_is_refused() -> None:
    op = OPS.validate_python([{"op": "split_clip", "clipId": CLIP, "atMs": 2000}])

    with pytest.raises(StudioOpError) as raised:
        apply_batch(one_clip(), op, ASSETS)

    assert raised.value.code is StudioErrorCode.INVALID_DOCUMENT


def test_placeholders_are_replaced_consistently() -> None:
    counter = Counter()
    placeholder = "00000000-0000-7000-8000-000000000001"
    ops = OPS.validate_python(
        [
            {"op": "add_track", "track": {"id": placeholder, "kind": "overlay", "name": "Title"}, "index": 0},
            {
                "op": "add_clip",
                "trackId": placeholder,
                "clip": {"kind": "text", "startMs": 0, "durationMs": 1000, "text": {"content": "Hi"}},
            },
        ]
    )

    edit = prepare_edit(document(), ops, ASSETS, {}, counter)

    track_ids = {track.id for track in edit.document.tracks}
    assert placeholder not in track_ids
    assert not any(PLACEHOLDER.fullmatch(track_id) for track_id in track_ids)
    assert isinstance(edit.ops[1], AddClipOp)
    assert edit.ops[1].track_id == edit.document.tracks[0].id
    assert edit.ops[1].clip.id is not None


def test_captions_are_resolved_from_word_timings_inside_the_clip() -> None:
    counter = Counter()
    words = {
        VID: [
            WordTiming("Before", 0, 400),
            WordTiming("Hello", 1000, 1400),
            WordTiming("there.", 1500, 1900),
            WordTiming("After", 9000, 9300),
        ]
    }
    ops = OPS.validate_python([{"op": "add_captions_from_transcript", "sourceClipId": CLIP}])
    start = one_clip()
    moved = apply_batch(
        start, OPS.validate_python([{"op": "trim_clip", "clipId": CLIP, "edge": "start", "toMs": 500}]), ASSETS
    )

    edit = prepare_edit(moved, ops, ASSETS, words, counter)

    applied = edit.ops[0]
    assert isinstance(applied, AddCaptionsFromTranscriptOp)
    assert applied.cues is not None
    assert [cue.content for cue in applied.cues] == ["Hello there."]
    assert applied.cues[0].start_ms == 1000
    caption_track = edit.document.tracks[0]
    assert caption_track.kind == "caption"
    assert caption_track.clips[0].text is not None


def test_captions_without_a_transcript_answer_a_clear_code() -> None:
    ops = OPS.validate_python([{"op": "add_captions_from_transcript", "sourceClipId": CLIP}])

    with pytest.raises(StudioOpError) as raised:
        prepare_edit(one_clip(), ops, ASSETS, {}, Counter())

    assert raised.value.code is StudioErrorCode.TRANSCRIPT_UNAVAILABLE
    assert raised.value.op_index == 0


def test_a_batch_is_all_or_nothing() -> None:
    start = one_clip()
    ops = OPS.validate_python(
        [
            {"op": "set_clip_properties", "clipId": CLIP, "volume": 0.2},
            {"op": "move_clip", "clipId": "018f0000-0000-7000-8000-0000000000ff", "startMs": 0},
        ]
    )

    with pytest.raises(StudioOpError) as raised:
        apply_batch(start, ops, ASSETS)

    assert raised.value.op_index == 1
    assert start.tracks[0].clips[0].volume == 1.0


def test_clips_stay_sorted_on_their_track() -> None:
    ops = OPS.validate_python(
        [
            {
                "op": "add_clip",
                "trackId": VIDEO_TRACK,
                "clip": {
                    "id": "018f0000-0000-7000-8000-000000000031",
                    "assetId": VID,
                    "kind": "video",
                    "startMs": 5000,
                    "durationMs": 1000,
                },
            },
            {
                "op": "add_clip",
                "trackId": VIDEO_TRACK,
                "clip": {
                    "id": "018f0000-0000-7000-8000-000000000032",
                    "assetId": VID,
                    "kind": "video",
                    "startMs": 0,
                    "durationMs": 1000,
                },
            },
        ]
    )

    result = apply_batch(document(), ops, ASSETS)

    track: Track = result.tracks[0]
    assert [clip.start_ms for clip in track.clips] == [0, 5000]
