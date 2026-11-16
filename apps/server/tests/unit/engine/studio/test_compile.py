from pathlib import Path

import pytest
from pydantic import TypeAdapter

from motionile.engine.studio import AssetFacts, StudioOp, TimelineDocument, apply_batch, empty_document
from motionile.engine.studio.compile import (
    ExportCanvas,
    ExportCompileError,
    atempo_factors,
    compile_export,
    export_canvas,
    filter_path,
)
from motionile.engine.studio.subtitles import escape_ass_text, render_track_subtitles

OPS = TypeAdapter(list[StudioOp])
VIDEO_TRACK = "018f0000-0000-7000-8000-000000000001"
AUDIO_TRACK = "018f0000-0000-7000-8000-000000000002"
OVERLAY_TRACK = "018f0000-0000-7000-8000-000000000003"
VID = "018f0000-0000-7000-8000-000000000010"
MUS = "018f0000-0000-7000-8000-000000000011"
C1 = "018f0000-0000-7000-8000-000000000020"
C2 = "018f0000-0000-7000-8000-000000000021"
A1 = "018f0000-0000-7000-8000-000000000022"
T1 = "018f0000-0000-7000-8000-000000000023"
ASSETS = {
    VID: AssetFacts(VID, "video", 10_000, 1280, 720, True),
    MUS: AssetFacts(MUS, "audio", 8_000, None, None, True),
}
SOURCES = {VID: Path("/work/inputs/video.mp4"), MUS: Path("/work/inputs/music.m4a")}
WORK = Path("/work/plan")
CANVAS = ExportCanvas(1280, 720, 30)
TITLE = "Sale: 50% {\\b1} off\nnow"


def timeline() -> TimelineDocument:
    ops = OPS.validate_python(
        [
            {
                "op": "add_clip",
                "trackId": VIDEO_TRACK,
                "clip": {"id": C1, "assetId": VID, "kind": "video", "startMs": 0, "durationMs": 3000, "fadeInMs": 300},
            },
            {
                "op": "add_clip",
                "trackId": VIDEO_TRACK,
                "clip": {
                    "id": C2,
                    "assetId": VID,
                    "kind": "video",
                    "startMs": 3000,
                    "durationMs": 2000,
                    "inMs": 4000,
                    "speed": 2.0,
                    "filters": {"brightness": 0.1, "contrast": 1.2, "saturation": 0.5},
                    "transform": {"x": 0.25, "y": 0.75, "scale": 0.5, "rotation": 15, "opacity": 0.7},
                },
            },
            {"op": "set_transition", "clipId": C2, "transition": {"kind": "crossfade", "durationMs": 500}},
            {
                "op": "add_clip",
                "trackId": AUDIO_TRACK,
                "clip": {"id": A1, "assetId": MUS, "kind": "audio", "startMs": 500, "durationMs": 4000, "volume": 0.5},
            },
            {"op": "add_track", "track": {"id": OVERLAY_TRACK, "kind": "overlay", "name": "Titles"}, "index": 0},
            {
                "op": "add_clip",
                "trackId": OVERLAY_TRACK,
                "clip": {"id": T1, "kind": "text", "startMs": 1000, "durationMs": 2000, "text": {"content": TITLE}},
            },
        ]
    )
    return apply_batch(empty_document("Demo", "16:9", 30, (VIDEO_TRACK, AUDIO_TRACK)), ops, ASSETS)


def compiled_graph(document: TimelineDocument) -> tuple[str, tuple[str, ...], dict[str, str]]:
    plan = compile_export(document, ASSETS, SOURCES, CANVAS, Path("/work/out.mp4"), work_directory=WORK)
    return plan.filter_script, plan.arguments, dict(plan.subtitles)


def test_the_graph_trims_retimes_and_places_each_clip() -> None:
    graph, _, _ = compiled_graph(timeline())

    assert "trim=start=0:end=3.5" in graph
    assert "trim=start=4:end=8,setpts=(PTS-STARTPTS)/2" in graph
    assert "eq=brightness=0.1:contrast=1.2:saturation=0.5" in graph
    assert "scale=w=640:h=360:force_original_aspect_ratio=decrease" in graph
    assert "rotate=a=0.261799" in graph
    assert "colorchannelmixer=aa=0.7" in graph
    assert "overlay=x=320-overlay_w/2:y=540-overlay_h/2" in graph
    assert "fade=t=in:st=0:d=0.3:alpha=1" in graph


def test_transitions_use_xfade_and_acrossfade_with_handles() -> None:
    graph, _, _ = compiled_graph(timeline())

    assert "xfade=transition=fade:duration=0.5:offset=3" in graph
    assert "acrossfade=d=0.5:c1=tri:c2=tri" in graph
    assert "atempo=2" in graph
    assert "adelay=delays=500:all=1" in graph
    assert "volume=0.5" in graph
    assert "amix=inputs=2" in graph


def test_text_is_burned_through_an_ass_file_and_never_in_the_graph() -> None:
    graph, arguments, subtitles = compiled_graph(timeline())

    assert "ass=filename='/work/plan/track-00.ass'" in graph
    assert "Sale" not in graph
    assert all("Sale" not in argument for argument in arguments)
    script = subtitles["track-00.ass"]
    assert "Sale: 50% " + chr(0xFF5B) + chr(0x29F5) + "b1" + chr(0xFF5D) + " off" in script
    assert "\\Nnow" in script
    assert "{\\b1}" not in script


def test_inputs_are_read_only_from_local_files_with_a_demuxer_allowlist() -> None:
    _, arguments, _ = compiled_graph(timeline())

    assert arguments.count("-protocol_whitelist") == 2
    assert arguments.count("file") == 2
    assert "-format_whitelist" in arguments
    assert "-filter_complex_script" in arguments
    assert str(WORK / "graph.txt") in arguments
    assert arguments[-1] == "/work/out.mp4"


def test_hidden_and_muted_tracks_are_left_out() -> None:
    document = timeline()
    tracks = [
        track.model_copy(update={"hidden": True}) if track.id == OVERLAY_TRACK else track for track in document.tracks
    ]
    tracks = [track.model_copy(update={"muted": True}) if track.id == AUDIO_TRACK else track for track in tracks]

    graph, _, subtitles = compiled_graph(document.model_copy(update={"tracks": tracks}))

    assert subtitles == {}
    assert "volume=0.5" not in graph


def test_an_empty_timeline_cannot_be_compiled() -> None:
    with pytest.raises(ExportCompileError):
        compiled_graph(empty_document("Empty", "16:9", 30, (VIDEO_TRACK, AUDIO_TRACK)))


def test_a_missing_source_is_refused() -> None:
    with pytest.raises(ExportCompileError):
        compile_export(timeline(), ASSETS, {VID: SOURCES[VID]}, CANVAS, Path("/work/out.mp4"), work_directory=WORK)


def test_a_timeline_without_sound_gets_silence() -> None:
    document = timeline()
    silent = document.model_copy(update={"tracks": [track for track in document.tracks if track.kind != "audio"]})
    quiet_assets = {VID: AssetFacts(VID, "video", 10_000, 1280, 720, False)}

    plan = compile_export(silent, quiet_assets, SOURCES, CANVAS, Path("/work/out.mp4"), work_directory=WORK)

    assert "anullsrc=r=48000:cl=stereo,atrim=duration=5[aout]" in plan.filter_script


@pytest.mark.parametrize(
    ("aspect", "resolution", "size"),
    [
        ("16:9", "1080p", (1920, 1080)),
        ("16:9", "720p", (1280, 720)),
        ("9:16", "720p", (720, 1280)),
        ("1:1", "1080p", (1080, 1080)),
    ],
)
def test_the_export_canvas_follows_the_aspect(aspect: str, resolution: str, size: tuple[int, int]) -> None:
    document = empty_document("x", "16:9", 30, (VIDEO_TRACK, AUDIO_TRACK))
    reshaped = apply_batch(document, OPS.validate_python([{"op": "set_project", "aspect": aspect}]), {})

    canvas = export_canvas(reshaped, "1080p" if resolution == "1080p" else "720p")

    assert (canvas.width, canvas.height) == size


@pytest.mark.parametrize(("speed", "factors"), [(1.0, []), (2.0, [2.0]), (4.0, [2.0, 2.0]), (0.25, [0.5, 0.5])])
def test_atempo_is_chained_inside_its_range(speed: float, factors: list[float]) -> None:
    assert atempo_factors(speed) == factors


def test_filter_paths_escape_quotes_and_colons() -> None:
    assert filter_path(Path("/work/a:b's.ass")) == "'/work/a\\:b\\'s.ass'"


def test_ass_text_cannot_inject_override_tags() -> None:
    escaped = escape_ass_text("{\\pos(0,0)}hi\\Nthere\nnext\x07")

    assert "{" not in escaped
    assert "}" not in escaped
    assert "\\pos" not in escaped
    assert escaped.endswith("\\Nnext")


def test_subtitle_events_carry_position_fades_and_styles() -> None:
    document = timeline()
    overlay = next(track for track in document.tracks if track.id == OVERLAY_TRACK)

    script = render_track_subtitles(overlay.clips, 1920, 1080)

    assert "PlayResX: 1920" in script
    assert "Dialogue: 0,0:00:01.00,0:00:03.00,Plain" in script
    assert "\\pos(960,540)" in script
    assert "\\fnGeist" in script
