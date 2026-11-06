import asyncio
import io
import os
import shutil
from pathlib import Path

import pytest
from PIL import Image

from motionile.engine.ffmpeg import FfmpegTools, run_ffmpeg
from motionile.engine.media.frames import (
    ClipExtraction,
    FfmpegClipExtractor,
    FrameSequenceError,
    extract_frame_sequence,
    frame_index,
)

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def tools() -> FfmpegTools:
    ffmpeg = os.environ.get("RENDER_FFMPEG_PATH") or shutil.which("ffmpeg")
    ffprobe = os.environ.get("RENDER_FFPROBE_PATH") or shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("ffmpeg and ffprobe are unavailable; set RENDER_FFMPEG_PATH and RENDER_FFPROBE_PATH")
    return FfmpegTools(ffmpeg=ffmpeg, ffprobe=ffprobe)


async def make_clip(tools: FfmpegTools, directory: Path, *, seconds: int, faststart: bool) -> bytes:
    path = directory / f"clip-{seconds}-{faststart}.mp4"
    movflags = ["-movflags", "+faststart"] if faststart else []
    await run_ffmpeg(
        tools,
        [
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=1920x1080:rate=25:duration={seconds}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            *movflags,
            "-y",
            str(path),
        ],
        timeout_seconds=120,
    )
    return await asyncio.to_thread(path.read_bytes)


@pytest.mark.parametrize("faststart", [True, False])
async def test_a_clip_becomes_a_trimmed_cover_cropped_webp_sequence(
    tools: FfmpegTools, tmp_path: Path, faststart: bool
) -> None:
    clip = await make_clip(tools, tmp_path, seconds=12, faststart=faststart)
    extraction = ClipExtraction(fps=30, width=720, height=1280, max_ms=8_000)

    sequence = await extract_frame_sequence(clip, extraction, tools, scratch=tmp_path)

    assert sequence.frame_count == 240
    assert sequence.duration_ms == 8_000
    for frame in (sequence.frames[0], sequence.frames[-1]):
        with Image.open(io.BytesIO(frame)) as image:
            assert image.format == "WEBP"
            assert image.size == (720, 1280)
    leftovers = await asyncio.to_thread(lambda: list(tmp_path.glob("motionile-clip-*")))
    assert leftovers == []


async def test_extraction_is_deterministic(tools: FfmpegTools, tmp_path: Path) -> None:
    clip = await make_clip(tools, tmp_path, seconds=3, faststart=True)
    extractor = FfmpegClipExtractor(tools, scratch=tmp_path)
    extraction = ClipExtraction(fps=30, width=640, height=360, max_ms=2_000)

    first = await extractor.extract(clip, extraction)
    second = await extractor.extract(clip, extraction)

    assert first.concatenated() == second.concatenated()
    last = frame_index(1_999.9, 0.0, first.fps, first.frame_count, loop=False)
    assert last == first.frame_count - 1


async def test_a_clip_shorter_than_the_limit_keeps_its_own_length(tools: FfmpegTools, tmp_path: Path) -> None:
    clip = await make_clip(tools, tmp_path, seconds=2, faststart=True)

    sequence = await extract_frame_sequence(
        clip, ClipExtraction(fps=30, width=640, height=360, max_ms=8_000), tools, scratch=tmp_path
    )

    assert 55 <= sequence.frame_count <= 61


async def test_non_mp4_input_is_refused(tools: FfmpegTools, tmp_path: Path) -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64)).save(buffer, format="PNG")

    with pytest.raises(FrameSequenceError):
        await extract_frame_sequence(
            buffer.getvalue(), ClipExtraction(fps=30, width=640, height=360, max_ms=1_000), tools, scratch=tmp_path
        )
