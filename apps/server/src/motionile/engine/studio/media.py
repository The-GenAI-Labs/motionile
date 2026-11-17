import asyncio
import json
import math
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Final, Literal

from motionile.engine.ffmpeg import FfmpegTools, MediaProbe, run_ffmpeg
from motionile.engine.studio.document import AssetKind

PROXY_WIDTH: Final = 1280
PROXY_HEIGHT: Final = 720
MAX_PROXY_FPS: Final = 60
DEFAULT_FPS: Final = Fraction(30, 1)
MAX_SOURCE_SIDE: Final = 4096
THUMBNAIL_WIDTH: Final = 160
THUMBNAIL_HEIGHT: Final = 90
MAX_THUMBNAILS: Final = 20
MIN_THUMBNAILS: Final = 1
SPEECH_SAMPLE_RATE: Final = 16_000
PEAK_SAMPLE_RATE: Final = 8_000
PEAKS_PER_SECOND: Final = 20
MAX_PEAKS: Final = 36_000
PEAK_SCALE: Final = 255
SAMPLE_BYTES: Final = 2
SAMPLE_MAX: Final = 32_768
ALLOWED_CONTAINERS: Final = frozenset({"mov", "mp4", "m4a", "3gp", "3g2", "mj2", "matroska", "webm", "mp3", "wav"})
ALLOWED_VIDEO_CODECS: Final = frozenset({"h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "prores"})
ALLOWED_AUDIO_CODECS: Final = frozenset(
    {"aac", "mp3", "opus", "vorbis", "flac", "alac", "pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le", "pcm_s16be"}
)
SOURCE_PROTOCOLS: Final = "file"
SOURCE_FORMATS: Final = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mp3,wav"

type RejectionCode = Literal[
    "studio_upload_unreadable",
    "studio_upload_format_unsupported",
    "studio_upload_too_long",
    "studio_upload_resolution_too_large",
]


class UploadRejectedError(ValueError):
    def __init__(self, code: RejectionCode, message: str) -> None:
        super().__init__(message)
        self.code: RejectionCode = code


@dataclass(frozen=True, slots=True)
class SourceFacts:
    kind: AssetKind
    container: str
    duration_ms: int
    width: int | None
    height: int | None
    has_audio: bool
    fps: Fraction | None


@dataclass(frozen=True, slots=True)
class WaveformPeaks:
    peaks_per_second: int
    duration_ms: int
    peaks: tuple[int, ...]

    def to_json(self) -> bytes:
        payload = {
            "version": 1,
            "peaksPerSecond": self.peaks_per_second,
            "durationMs": self.duration_ms,
            "peaks": list(self.peaks),
        }
        return json.dumps(payload, separators=(",", ":")).encode()


def container_of(probe: MediaProbe) -> str | None:
    names = [name for name in probe.format_name.split(",") if name in ALLOWED_CONTAINERS]
    return names[0] if names else None


def source_facts(probe: MediaProbe, *, max_duration_ms: int) -> SourceFacts:
    container = container_of(probe)
    if container is None:
        raise UploadRejectedError("studio_upload_format_unsupported", "Upload an MP4, MOV, WebM, MP3 or WAV file.")
    videos = [stream for stream in probe.video_streams if stream.codec_name in ALLOWED_VIDEO_CODECS]
    audios = [stream for stream in probe.audio_streams if stream.codec_name in ALLOWED_AUDIO_CODECS]
    if not videos and not audios:
        raise UploadRejectedError("studio_upload_format_unsupported", "The file has no supported video or audio.")
    duration = probe.duration_ms or max((stream.duration_ms or 0 for stream in (*videos, *audios)), default=0)
    if duration <= 0:
        raise UploadRejectedError("studio_upload_unreadable", "The length of the file cannot be read.")
    if duration > max_duration_ms:
        raise UploadRejectedError("studio_upload_too_long", "The file is longer than the upload limit.")
    if not videos:
        return SourceFacts("audio", container, duration, None, None, True, None)
    video = videos[0]
    if video.width is None or video.height is None:
        raise UploadRejectedError("studio_upload_unreadable", "The size of the video cannot be read.")
    if max(video.width, video.height) > MAX_SOURCE_SIDE:
        raise UploadRejectedError("studio_upload_resolution_too_large", "Upload video up to 4096 pixels on a side.")
    return SourceFacts("video", container, duration, video.width, video.height, bool(audios), video.frame_rate)


def proxy_fps(facts: SourceFacts) -> int:
    rate = facts.fps or DEFAULT_FPS
    return max(1, min(MAX_PROXY_FPS, round(float(rate))))


def source_arguments(source: Path) -> list[str]:
    return ["-protocol_whitelist", SOURCE_PROTOCOLS, "-format_whitelist", SOURCE_FORMATS, "-i", str(source)]


def proxy_arguments(source: Path, output: Path, facts: SourceFacts) -> list[str]:
    if facts.kind == "audio":
        return [
            "-y",
            *source_arguments(source),
            "-map",
            "0:a:0",
            "-vn",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(output),
        ]
    fps = proxy_fps(facts)
    scale = (
        f"scale=w={PROXY_WIDTH}:h={PROXY_HEIGHT}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        f"fps={fps},format=yuv420p"
    )
    audio = ["-map", "0:a:0", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2"] if facts.has_audio else ["-an"]
    return [
        "-y",
        *source_arguments(source),
        "-map",
        "0:v:0",
        "-vf",
        scale,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-profile:v",
        "high",
        "-g",
        str(fps),
        "-keyint_min",
        str(fps),
        "-sc_threshold",
        "0",
        "-force_key_frames",
        "expr:gte(t,n_forced*1)",
        *audio,
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(output),
    ]


async def transcode_proxy(
    tools: FfmpegTools, source: Path, output: Path, facts: SourceFacts, *, timeout_seconds: float
) -> None:
    await run_ffmpeg(tools, proxy_arguments(source, output, facts), timeout_seconds=timeout_seconds)


async def extract_poster(
    tools: FfmpegTools, proxy: Path, output: Path, duration_ms: int, *, timeout_seconds: float
) -> None:
    at = f"{duration_ms / 2000:.3f}"
    arguments = ["-y", "-ss", at, *source_arguments(proxy), "-frames:v", "1", "-q:v", "3", "-f", "image2", str(output)]
    await run_ffmpeg(tools, arguments, timeout_seconds=timeout_seconds)


def thumbnail_count(duration_ms: int) -> int:
    return max(MIN_THUMBNAILS, min(MAX_THUMBNAILS, math.ceil(duration_ms / 1000)))


async def extract_thumbnails(
    tools: FfmpegTools, proxy: Path, output: Path, duration_ms: int, *, timeout_seconds: float
) -> int:
    count = thumbnail_count(duration_ms)
    interval = max(duration_ms / count / 1000, 0.04)
    graph = (
        f"fps=1/{interval:.3f},scale=w={THUMBNAIL_WIDTH}:h={THUMBNAIL_HEIGHT}:force_original_aspect_ratio=decrease,"
        f"pad={THUMBNAIL_WIDTH}:{THUMBNAIL_HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,tile={count}x1"
    )
    arguments = ["-y", *source_arguments(proxy), "-vf", graph, "-frames:v", "1", "-q:v", "4", str(output)]
    await run_ffmpeg(tools, arguments, timeout_seconds=timeout_seconds)
    return count


async def sample_frames(  # noqa: PLR0913
    tools: FfmpegTools, proxy: Path, directory: Path, duration_ms: int, count: int, *, timeout_seconds: float
) -> list[Path]:
    frames: list[Path] = []
    for index in range(count):
        at = duration_ms * (index + 1) / (count + 1) / 1000
        target = directory / f"sample-{index}.jpg"
        arguments = ["-y", "-ss", f"{at:.3f}", *source_arguments(proxy), "-frames:v", "1", "-q:v", "3", str(target)]
        await run_ffmpeg(tools, arguments, timeout_seconds=timeout_seconds)
        frames.append(target)
    return frames


def peaks_from_samples(raw: bytes, duration_ms: int) -> WaveformPeaks:
    samples = memoryview(raw)[: len(raw) - len(raw) % SAMPLE_BYTES].cast("h")
    total = len(samples)
    buckets = max(1, min(MAX_PEAKS, math.ceil(duration_ms / 1000 * PEAKS_PER_SECOND)))
    peaks: list[int] = []
    for index in range(buckets):
        start = total * index // buckets
        end = max(start + 1, total * (index + 1) // buckets)
        window = samples[start:end] if start < total else memoryview(b"\x00\x00").cast("h")
        loudest = max(max(window, default=0), -min(window, default=0))
        peaks.append(min(PEAK_SCALE, round(loudest * PEAK_SCALE / SAMPLE_MAX)))
    return WaveformPeaks(round(buckets * 1000 / max(duration_ms, 1)), duration_ms, tuple(peaks))


async def waveform_peaks(
    tools: FfmpegTools, source: Path, duration_ms: int, *, timeout_seconds: float
) -> WaveformPeaks:
    arguments = [
        *source_arguments(source),
        "-map",
        "0:a:0",
        "-ac",
        "1",
        "-ar",
        str(PEAK_SAMPLE_RATE),
        "-f",
        "s16le",
        "pipe:1",
    ]
    result = await run_ffmpeg(tools, arguments, timeout_seconds=timeout_seconds)
    return await asyncio.to_thread(peaks_from_samples, result.stdout, duration_ms)


async def extract_speech(tools: FfmpegTools, source: Path, output: Path, *, timeout_seconds: float) -> None:
    arguments = [
        "-y",
        *source_arguments(source),
        "-map",
        "0:a:0",
        "-ac",
        "1",
        "-ar",
        str(SPEECH_SAMPLE_RATE),
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        str(output),
    ]
    await run_ffmpeg(tools, arguments, timeout_seconds=timeout_seconds)
