import json
import math
from pathlib import Path

import pytest
from tests.unit.engine.media.parity_cases import PARITY_FIXTURE, parity_document
from tests.unit.engine.media.support import webp_frame

from motionile.engine.ffmpeg import FfmpegTools, MediaProbe, StreamInfo
from motionile.engine.media.frames import (
    ClipExtraction,
    ClipLimits,
    FrameSequence,
    FrameSequenceError,
    check_probe,
    extract_frame_sequence,
    extraction_arguments,
    frame_index,
    moderation_sample_indices,
    sampled_frames,
    split_webp_stream,
)


def test_the_parity_fixture_matches_the_python_implementation() -> None:
    stored = json.loads(PARITY_FIXTURE.read_text(encoding="utf-8"))

    assert stored == parity_document()
    assert len(stored["cases"]) > 1000


@pytest.mark.parametrize(
    ("times", "loop", "expected"),
    [
        ((0.0, 0.0), False, 0),
        ((-50.0, 0.0), False, 0),
        ((1000 / 30, 0.0), False, 1),
        ((2 * 1000 / 30, 0.0), False, 2),
        ((2 * 1000 / 30 - 0.01, 0.0), False, 1),
        ((10_000.0, 0.0), False, 9),
        ((10 * 1000 / 30, 0.0), True, 0),
        ((11 * 1000 / 30, 0.0), True, 1),
        ((600.0, 500.0), False, 3),
        ((499.0, 500.0), True, 0),
        ((math.nan, 0.0), False, 0),
        ((math.inf, 0.0), True, 0),
    ],
)
def test_frame_index_maps_timeline_time_to_a_frame(times: tuple[float, float], loop: bool, expected: int) -> None:
    t_ms, start_ms = times

    assert frame_index(t_ms, start_ms, 30, 10, loop=loop) == expected


def test_every_rendered_frame_time_lands_on_its_own_frame() -> None:
    fps = 30
    indices = [frame_index(frame * 1000 / fps, 0.0, fps, 240, loop=False) for frame in range(240)]

    assert indices == list(range(240))


def test_frame_index_refuses_an_empty_sequence() -> None:
    with pytest.raises(FrameSequenceError):
        frame_index(0.0, 0.0, 30, 0, loop=False)


def test_a_concatenated_webp_stream_splits_back_into_frames() -> None:
    frames = (webp_frame("a"), webp_frame("b"), webp_frame("c"))
    sequence = FrameSequence(frames=frames, fps=30, width=640, height=360)

    assert split_webp_stream(sequence.concatenated()) == frames
    assert sequence.frame_count == 3
    assert sequence.duration_ms == 100


@pytest.mark.parametrize(
    "stream",
    [b"RIFF", b"JUNK\x04\x00\x00\x00WEBP", b"RIFF\xff\x00\x00\x00WEBPVP8 ", b"RIFF\x02\x00\x00\x00WEBP"],
)
def test_malformed_streams_are_refused(stream: bytes) -> None:
    with pytest.raises(FrameSequenceError):
        split_webp_stream(stream)


def test_a_stream_with_too_many_frames_is_refused() -> None:
    stream = webp_frame("a") * 3

    with pytest.raises(FrameSequenceError):
        split_webp_stream(stream, max_frames=2)


def test_moderation_samples_include_the_first_and_last_frame_and_one_per_second() -> None:
    assert moderation_sample_indices(240, 30) == (0, 30, 60, 90, 120, 150, 180, 210, 239)
    assert moderation_sample_indices(1, 30) == (0,)
    assert moderation_sample_indices(0, 30) == ()


def test_sampled_frames_return_the_indexed_bytes() -> None:
    frames = tuple(webp_frame(str(index)) for index in range(45))
    sequence = FrameSequence(frames=frames, fps=30, width=640, height=360)

    assert [index for index, _ in sampled_frames(sequence)] == [0, 30, 44]
    assert sampled_frames(sequence)[1][1] == frames[30]


def test_extraction_arguments_restrict_protocols_and_demuxers() -> None:
    extraction = ClipExtraction(fps=30, width=1280, height=720, max_ms=6_000)

    arguments = extraction_arguments(Path("clip.mp4"), extraction)

    assert arguments[:4] == ["-format_whitelist", "mov", "-protocol_whitelist", "file"]
    assert arguments[arguments.index("-t") + 1] == "6.000"
    assert arguments[arguments.index("-frames:v") + 1] == "180"
    assert "fps=30,scale=1280:720:force_original_aspect_ratio=increase" in arguments[arguments.index("-vf") + 1]
    assert arguments[-3:] == ["-f", "image2pipe", "pipe:1"]
    assert "-an" in arguments


@pytest.mark.parametrize(
    ("fps", "width", "max_ms"),
    [(0, 1280, 1000), (30, 1281, 1000), (30, 1280, 40_000)],
)
def test_invalid_extractions_are_refused(fps: int, width: int, max_ms: int) -> None:
    with pytest.raises(FrameSequenceError):
        ClipExtraction(fps=fps, width=width, height=720, max_ms=max_ms)


def stream(width: int | None, height: int | None, duration_ms: int | None = 5_000) -> StreamInfo:
    return StreamInfo(
        index=0,
        kind="video",
        codec_name="h264",
        profile=None,
        sample_rate=None,
        channels=None,
        width=width,
        height=height,
        pix_fmt="yuv420p",
        color_space=None,
        color_primaries=None,
        color_transfer=None,
        color_range=None,
        frame_count=None,
        frame_rate=None,
        duration_ms=duration_ms,
        bit_rate=None,
    )


@pytest.mark.parametrize(
    "probe",
    [
        MediaProbe("matroska,webm", 5_000, None, (stream(1920, 1080),)),
        MediaProbe("mov,mp4,m4a,3gp,3g2,mj2", 5_000, None, ()),
        MediaProbe("mov,mp4,m4a,3gp,3g2,mj2", 5_000, None, (stream(8192, 4320),)),
        MediaProbe("mov,mp4,m4a,3gp,3g2,mj2", None, None, (stream(1920, 1080, None),)),
        MediaProbe("mov,mp4,m4a,3gp,3g2,mj2", 900_000, None, (stream(1920, 1080),)),
    ],
)
def test_unsuitable_clips_are_refused_before_decoding(probe: MediaProbe) -> None:
    with pytest.raises(FrameSequenceError):
        check_probe(probe, ClipLimits())


def test_a_suitable_clip_passes_the_probe_check() -> None:
    check_probe(MediaProbe("mov,mp4,m4a,3gp,3g2,mj2", 5_000, None, (stream(1920, 1080),)), ClipLimits())


async def test_an_empty_clip_is_refused_without_running_ffmpeg() -> None:
    extraction = ClipExtraction(fps=30, width=1280, height=720, max_ms=1000)

    with pytest.raises(FrameSequenceError):
        await extract_frame_sequence(b"", extraction, FfmpegTools(ffmpeg="missing-ffmpeg", ffprobe="missing"))
