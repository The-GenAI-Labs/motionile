import os
import shutil
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from motionile.engine.ffmpeg import FfmpegTools, probe_file, run_ffmpeg
from motionile.engine.studio import AssetFacts, StudioOp, apply_batch, empty_document
from motionile.engine.studio.compile import ExportCanvas, compile_export, run_export
from motionile.engine.studio.media import (
    extract_poster,
    extract_thumbnails,
    source_facts,
    transcode_proxy,
    waveform_peaks,
)

OPS = TypeAdapter(list[StudioOp])
VIDEO_TRACK = "018f0000-0000-7000-8000-000000000001"
AUDIO_TRACK = "018f0000-0000-7000-8000-000000000002"
OVERLAY_TRACK = "018f0000-0000-7000-8000-000000000003"
RED = "018f0000-0000-7000-8000-000000000010"
BLUE = "018f0000-0000-7000-8000-000000000011"
TIMEOUT = 120.0
RGB_BYTES = 3


@pytest.fixture(scope="module")
def tools() -> FfmpegTools:
    ffmpeg = os.environ.get("RENDER_FFMPEG_PATH") or shutil.which("ffmpeg")
    ffprobe = os.environ.get("RENDER_FFPROBE_PATH") or shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("ffmpeg and ffprobe are unavailable; set RENDER_FFMPEG_PATH and RENDER_FFPROBE_PATH")
    return FfmpegTools(ffmpeg=ffmpeg, ffprobe=ffprobe)


async def color_clip(tools: FfmpegTools, path: Path, color: str, frequency: int) -> Path:
    await run_ffmpeg(
        tools,
        [
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=640x360:r=30:d=2",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={frequency}:duration=2",
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(path),
        ],
        timeout_seconds=TIMEOUT,
    )
    return path


async def frame_rgb(tools: FfmpegTools, path: Path, index: int) -> tuple[int, int, int]:
    result = await run_ffmpeg(
        tools,
        [
            "-i",
            str(path),
            "-vf",
            f"select=eq(n\\,{index}),scale=1:1:flags=area",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ],
        timeout_seconds=TIMEOUT,
    )
    red, green, blue = result.stdout[:RGB_BYTES]
    return red, green, blue


@pytest.mark.slow
async def test_the_export_cuts_exactly_at_clip_boundaries(tools: FfmpegTools, tmp_path: Path) -> None:
    red = await color_clip(tools, tmp_path / "red.mp4", "red", 440)
    blue = await color_clip(tools, tmp_path / "blue.mp4", "blue", 880)
    assets = {
        RED: AssetFacts(RED, "video", 2000, 640, 360, True),
        BLUE: AssetFacts(BLUE, "video", 2000, 640, 360, True),
    }
    ops = OPS.validate_python(
        [
            {
                "op": "add_clip",
                "trackId": VIDEO_TRACK,
                "clip": {
                    "id": "018f0000-0000-7000-8000-000000000020",
                    "assetId": RED,
                    "kind": "video",
                    "startMs": 0,
                    "durationMs": 1000,
                },
            },
            {
                "op": "add_clip",
                "trackId": VIDEO_TRACK,
                "clip": {
                    "id": "018f0000-0000-7000-8000-000000000021",
                    "assetId": BLUE,
                    "kind": "video",
                    "startMs": 1000,
                    "durationMs": 1000,
                    "inMs": 500,
                },
            },
            {"op": "add_track", "track": {"id": OVERLAY_TRACK, "kind": "overlay", "name": "Titles"}, "index": 0},
            {
                "op": "add_clip",
                "trackId": OVERLAY_TRACK,
                "clip": {
                    "id": "018f0000-0000-7000-8000-000000000022",
                    "kind": "text",
                    "startMs": 1500,
                    "durationMs": 400,
                    "text": {"content": "Golden {\\b1}: it's 100%"},
                    "transform": {"y": 0.1},
                },
            },
        ]
    )
    document = apply_batch(empty_document("Golden", "16:9", 30, (VIDEO_TRACK, AUDIO_TRACK)), ops, assets)
    output = tmp_path / "export.mp4"
    plan = compile_export(
        document, assets, {RED: red, BLUE: blue}, ExportCanvas(1280, 720, 30), output, work_directory=tmp_path / "plan"
    )

    await run_export(tools, plan, tmp_path / "plan", timeout_seconds=TIMEOUT)

    probe = await probe_file(tools, output, count_frames=True)
    video = probe.video_streams[0]
    assert (video.width, video.height) == (1280, 720)
    assert video.frame_count == 60
    assert len(probe.audio_streams) == 1
    last_red = await frame_rgb(tools, output, 29)
    first_blue = await frame_rgb(tools, output, 30)
    assert last_red[0] > 200 > last_red[2]
    assert first_blue[2] > 200 > first_blue[0]


@pytest.mark.slow
async def test_an_upload_becomes_a_keyframed_proxy_with_poster_strip_and_peaks(
    tools: FfmpegTools, tmp_path: Path
) -> None:
    source = await color_clip(tools, tmp_path / "source.mp4", "green", 330)
    facts = source_facts(await probe_file(tools, source), max_duration_ms=60_000)
    proxy = tmp_path / "proxy.mp4"

    await transcode_proxy(tools, source, proxy, facts, timeout_seconds=TIMEOUT)
    await extract_poster(tools, proxy, tmp_path / "poster.jpg", facts.duration_ms, timeout_seconds=TIMEOUT)
    count = await extract_thumbnails(tools, proxy, tmp_path / "strip.jpg", facts.duration_ms, timeout_seconds=TIMEOUT)
    peaks = await waveform_peaks(tools, source, facts.duration_ms, timeout_seconds=TIMEOUT)

    probe = await probe_file(tools, proxy)
    assert facts.kind == "video"
    assert facts.has_audio
    assert probe.video_streams[0].codec_name == "h264"
    assert probe.audio_streams[0].codec_name == "aac"
    assert (tmp_path / "poster.jpg").stat().st_size > 0
    assert count == 2
    assert len(peaks.peaks) == 40
    assert max(peaks.peaks) > 0
