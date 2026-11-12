import asyncio
import math
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from motionile.engine.ffmpeg import FfmpegError, FfmpegTools, MediaProbe, probe_file, run_ffmpeg
from motionile.engine.media.types import MAX_SEQUENCE_FPS, MAX_SEQUENCE_FRAMES, MAX_SEQUENCE_MS

RIFF_MAGIC: Final = b"RIFF"
WEBP_MAGIC: Final = b"WEBP"
RIFF_HEADER_BYTES: Final = 8
RIFF_FORM_BYTES: Final = 12
MS_PER_SECOND: Final = 1000
FRAME_INDEX_EPSILON: Final = 1e-6
CLIP_DEMUXERS: Final = "mov"
CLIP_PROTOCOLS: Final = "file"
STAGED_CLIP_NAME: Final = "clip.mp4"
ACCEPTED_CONTAINERS: Final = frozenset({"mov", "mp4", "m4a", "3gp", "3g2", "mj2"})
DEFAULT_SAMPLE_EVERY_MS: Final = 1000


class FrameSequenceError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class FrameSequence:
    frames: tuple[bytes, ...] = field(repr=False)
    fps: int
    width: int
    height: int

    def __post_init__(self) -> None:
        if not self.frames or len(self.frames) > MAX_SEQUENCE_FRAMES:
            raise FrameSequenceError("a frame sequence has between one and the maximum number of frames")
        if not 1 <= self.fps <= MAX_SEQUENCE_FPS:
            raise FrameSequenceError("the frame rate is out of range")

    @property
    def frame_count(self) -> int:
        return len(self.frames)

    @property
    def duration_ms(self) -> int:
        return max(1, math.ceil(self.frame_count * MS_PER_SECOND / self.fps))

    def concatenated(self) -> bytes:
        return b"".join(self.frames)


@dataclass(frozen=True, slots=True)
class ClipLimits:
    max_input_bytes: int = 200 * 1024 * 1024
    max_source_side: int = 4096
    max_source_ms: int = 600_000


@dataclass(frozen=True, slots=True)
class ClipExtraction:
    fps: int
    width: int
    height: int
    max_ms: int
    quality: int = 80
    timeout_seconds: float = 120.0
    limits: ClipLimits = field(default_factory=ClipLimits)

    def __post_init__(self) -> None:
        if not 1 <= self.fps <= MAX_SEQUENCE_FPS:
            raise FrameSequenceError("the frame rate is out of range")
        if not 1 <= self.max_ms <= MAX_SEQUENCE_MS:
            raise FrameSequenceError("the clip length is out of range")
        if self.width < 2 or self.height < 2 or self.width % 2 or self.height % 2:  # noqa: PLR2004
            raise FrameSequenceError("the frame size must be positive and even")

    @property
    def max_frames(self) -> int:
        return min(MAX_SEQUENCE_FRAMES, max(1, self.max_ms * self.fps // MS_PER_SECOND))


def frame_index(t_ms: float, start_ms: float, fps: int, frame_count: int, *, loop: bool) -> int:
    if frame_count < 1 or fps < 1:
        raise FrameSequenceError("a sequence has at least one frame and a positive frame rate")
    if not (math.isfinite(t_ms) and math.isfinite(start_ms)):
        return 0
    local_ms = t_ms - start_ms
    if local_ms <= 0:
        return 0
    index = math.floor((local_ms * fps) / MS_PER_SECOND + FRAME_INDEX_EPSILON)
    if loop:
        return index % frame_count
    return min(index, frame_count - 1)


def split_webp_stream(stream: bytes, *, max_frames: int = MAX_SEQUENCE_FRAMES) -> tuple[bytes, ...]:
    frames: list[bytes] = []
    offset = 0
    while offset < len(stream):
        header = stream[offset : offset + RIFF_FORM_BYTES]
        if len(header) < RIFF_FORM_BYTES or header[:4] != RIFF_MAGIC or header[8:12] != WEBP_MAGIC:
            raise FrameSequenceError("the stream is not a sequence of WebP files")
        size = int.from_bytes(header[4:8], "little")
        end = offset + RIFF_HEADER_BYTES + size
        if size < len(WEBP_MAGIC) or end > len(stream):
            raise FrameSequenceError("a WebP frame is truncated")
        frames.append(stream[offset:end])
        if len(frames) > max_frames:
            raise FrameSequenceError("the stream has too many frames")
        offset = end
    return tuple(frames)


def moderation_sample_indices(
    frame_count: int, fps: int, *, every_ms: int = DEFAULT_SAMPLE_EVERY_MS
) -> tuple[int, ...]:
    if frame_count < 1:
        return ()
    step = max(1, fps * every_ms // MS_PER_SECOND)
    indices = {0, frame_count - 1, *range(0, frame_count, step)}
    return tuple(sorted(indices))


def sampled_frames(sequence: FrameSequence, *, every_ms: int = DEFAULT_SAMPLE_EVERY_MS) -> list[tuple[int, bytes]]:
    return [
        (index, sequence.frames[index])
        for index in moderation_sample_indices(sequence.frame_count, sequence.fps, every_ms=every_ms)
    ]


def extraction_arguments(source: Path, extraction: ClipExtraction) -> list[str]:
    width, height = extraction.width, extraction.height
    filters = (
        f"fps={extraction.fps},"
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height},setsar=1"
    )
    return [
        "-format_whitelist",
        CLIP_DEMUXERS,
        "-protocol_whitelist",
        CLIP_PROTOCOLS,
        "-t",
        f"{extraction.max_ms / MS_PER_SECOND:.3f}",
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-an",
        "-sn",
        "-dn",
        "-vf",
        filters,
        "-frames:v",
        str(extraction.max_frames),
        "-c:v",
        "libwebp",
        "-lossless",
        "0",
        "-quality",
        str(extraction.quality),
        "-compression_level",
        "4",
        "-preset",
        "photo",
        "-f",
        "image2pipe",
        "pipe:1",
    ]


def check_probe(probe: MediaProbe, limits: ClipLimits) -> None:
    containers = set(probe.format_name.split(","))
    if not containers & ACCEPTED_CONTAINERS:
        raise FrameSequenceError("the clip is not an MP4 or QuickTime file")
    videos = probe.video_streams
    if not videos:
        raise FrameSequenceError("the clip has no video stream")
    stream = videos[0]
    if stream.width is None or stream.height is None:
        raise FrameSequenceError("the clip has no frame size")
    if max(stream.width, stream.height) > limits.max_source_side:
        raise FrameSequenceError("the clip resolution is too large")
    duration = probe.duration_ms or stream.duration_ms
    if duration is None or duration > limits.max_source_ms:
        raise FrameSequenceError("the clip duration is unknown or too long")


async def extract_staged(path: Path, extraction: ClipExtraction, tools: FfmpegTools) -> FrameSequence:
    check_probe(await probe_file(tools, path), extraction.limits)
    result = await run_ffmpeg(tools, extraction_arguments(path, extraction), timeout_seconds=extraction.timeout_seconds)
    frames = split_webp_stream(result.stdout, max_frames=extraction.max_frames)
    if not frames:
        raise FrameSequenceError("the clip produced no frames")
    return FrameSequence(frames=frames, fps=extraction.fps, width=extraction.width, height=extraction.height)


async def extract_frame_sequence(
    clip: bytes, extraction: ClipExtraction, tools: FfmpegTools, *, scratch: Path | None = None
) -> FrameSequence:
    if not clip or len(clip) > extraction.limits.max_input_bytes:
        raise FrameSequenceError("the clip is empty or too large")
    directory = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="motionile-clip-", dir=scratch))
    try:
        staged = directory / STAGED_CLIP_NAME
        await asyncio.to_thread(staged.write_bytes, clip)
        return await extract_staged(staged, extraction, tools)
    except FfmpegError as error:
        raise FrameSequenceError("the clip could not be decoded") from error
    finally:
        await asyncio.to_thread(shutil.rmtree, directory, ignore_errors=True)


@dataclass(frozen=True, slots=True)
class FfmpegClipExtractor:
    tools: FfmpegTools
    scratch: Path | None = None

    async def extract(self, clip: bytes, extraction: ClipExtraction) -> FrameSequence:
        return await extract_frame_sequence(clip, extraction, self.tools, scratch=self.scratch)
