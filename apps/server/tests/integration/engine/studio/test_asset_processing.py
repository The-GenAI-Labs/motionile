import asyncio
import os
import shutil
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.studio import StudioHarness, build_studio_harness, chunks_of

from motionile.core.ids import new_id
from motionile.engine.audio.models import Transcript, WordTiming
from motionile.engine.ffmpeg import FfmpegTools, run_ffmpeg
from motionile.modules.media import (
    studio_asset_private_prefix,
    studio_imported_key,
    studio_original_key,
    studio_poster_key,
    studio_proxy_key,
    studio_thumbnails_key,
    studio_transcript_key,
    studio_waveform_key,
)
from motionile.modules.studio.domain import AssetSource, AssetStatus, TranscriptStatus
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.models import StudioAsset
from motionile.modules.studio.pipeline import AssetProcessor, WorkerConfig
from motionile.modules.studio.schemas import ProjectCreateRequest

USER = UUID("01939a5e-0000-7000-8000-0000000000c1")
JOB = UUID("01939a5e-0000-7000-8000-0000000000c2")
RENDITION_KEY = f"media/u/{USER}/renders/01939a5e-0000-7000-8000-0000000000c3/16x9.mp4"
TIMEOUT = 120.0
SAMPLED_FRAMES = 3


@pytest.fixture(scope="module")
def tools() -> FfmpegTools:
    ffmpeg = os.environ.get("RENDER_FFMPEG_PATH") or shutil.which("ffmpeg")
    ffprobe = os.environ.get("RENDER_FFPROBE_PATH") or shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("ffmpeg and ffprobe are unavailable; set RENDER_FFMPEG_PATH and RENDER_FFPROBE_PATH")
    return FfmpegTools(ffmpeg=ffmpeg, ffprobe=ffprobe)


class QuietEvents(StudioEvents):
    def __init__(self) -> None:
        self.changes: list[tuple[UUID, str]] = []

    async def export_changed(self, export_id: UUID, status: str, progress: int, error_code: str | None) -> None:
        del export_id, status, progress, error_code

    async def asset_changed(self, project_id: UUID, asset_id: UUID, status: str) -> None:
        del project_id
        self.changes.append((asset_id, status))


class WordsTranscriber:
    name = "fake"

    async def transcribe(self, audio: bytes, filename: str, language: str | None) -> Transcript:
        del filename, language
        assert audio
        return Transcript("Hello there", (WordTiming("Hello", 0, 400), WordTiming("there", 450, 900)))


class CountingFrames:
    def __init__(self) -> None:
        self.frames: list[int] = []

    async def screen(self, user_id: UUID, asset_id: UUID, frame: bytes) -> None:
        del user_id, asset_id
        self.frames.append(len(frame))


class OneRendition:
    async def rendition_key(self, session: AsyncSession, user_id: UUID, job_id: UUID, aspect: str) -> str | None:
        del session
        return RENDITION_KEY if (user_id, job_id, aspect) == (USER, JOB, "16:9") else None


async def sample_video(tools: FfmpegTools, path: Path) -> bytes:
    await run_ffmpeg(
        tools,
        [
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=640x360:r=30:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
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
    return await asyncio.to_thread(path.read_bytes)


async def pending_asset(harness: StudioHarness, project_id: UUID, source: AssetSource) -> StudioAsset:
    imported = source is AssetSource.MOTIONILE_JOB
    asset = StudioAsset(
        id=new_id(),
        project_id=project_id,
        user_id=USER,
        source=source.value,
        source_job_id=JOB if imported else None,
        source_aspect="16:9" if imported else None,
        kind="video",
        status=AssetStatus.PENDING.value,
        label="clip.mp4",
        original_extension="mp4",
        original_size_bytes=0,
        has_audio=False,
        thumbnail_count=0,
        transcript_status=TranscriptStatus.PENDING.value,
    )
    async with harness.world.transaction() as session:
        await harness.world.store(session).add(asset)
    return asset


def processor(
    harness: StudioHarness, tools: FfmpegTools, work: Path, events: QuietEvents, frames: CountingFrames
) -> AssetProcessor:
    return AssetProcessor(
        harness.service,
        events,
        WorkerConfig(tools, work, TIMEOUT, TIMEOUT),
        transcriber=WordsTranscriber(),
        frames=frames,
        renditions=OneRendition(),
    )


async def stored_asset(harness: StudioHarness, asset_id: UUID) -> StudioAsset:
    async with harness.world.transaction() as session:
        asset = await harness.world.store(session).asset_for_task(asset_id)
    assert asset is not None
    return asset


async def test_an_imported_video_is_processed_without_writing_private_objects(
    tools: FfmpegTools, tmp_path: Path
) -> None:
    harness = build_studio_harness()
    project = await harness.service.create_project(USER, ProjectCreateRequest(name="Imports"))
    video = await sample_video(tools, tmp_path / "rendition.mp4")
    await harness.storage.put(RENDITION_KEY, chunks_of(video), content_type="video/mp4")
    asset = await pending_asset(harness, project.id, AssetSource.MOTIONILE_JOB)
    events, frames = QuietEvents(), CountingFrames()

    await processor(harness, tools, tmp_path, events, frames).process(asset.id)

    ready = await stored_asset(harness, asset.id)
    assert ready.status == AssetStatus.READY.value
    assert ready.duration_ms is not None
    assert abs(ready.duration_ms - 2000) <= 100
    assert ready.transcript_status == TranscriptStatus.READY.value
    keys = set(harness.storage.objects)
    assert {
        studio_imported_key(USER, project.id, asset.id, "mp4"),
        studio_proxy_key(USER, project.id, asset.id, "mp4"),
        studio_poster_key(USER, project.id, asset.id),
        studio_thumbnails_key(USER, project.id, asset.id),
        studio_waveform_key(USER, project.id, asset.id),
        studio_transcript_key(USER, project.id, asset.id),
    } <= keys
    assert not any(key.startswith("private/") for key in keys)
    assert frames.frames == []
    assert events.changes == [(asset.id, AssetStatus.READY.value)]


async def test_an_uploaded_video_has_its_frames_screened_and_only_its_original_is_private(
    tools: FfmpegTools, tmp_path: Path
) -> None:
    harness = build_studio_harness()
    project = await harness.service.create_project(USER, ProjectCreateRequest(name="Uploads"))
    asset = await pending_asset(harness, project.id, AssetSource.UPLOAD)
    original = studio_original_key(USER, project.id, asset.id, "mp4")
    video = await sample_video(tools, tmp_path / "upload.mp4")
    await harness.storage.put(original, chunks_of(video), content_type="video/mp4")
    frames = CountingFrames()

    await processor(harness, tools, tmp_path, QuietEvents(), frames).process(asset.id)

    assert (await stored_asset(harness, asset.id)).status == AssetStatus.READY.value
    assert len(frames.frames) == SAMPLED_FRAMES
    private = [key for key in harness.storage.objects if key.startswith("private/")]
    assert private == [original]
    assert original.startswith(studio_asset_private_prefix(USER, project.id, asset.id))


async def test_an_import_whose_rendition_is_gone_fails_with_a_code(tools: FfmpegTools, tmp_path: Path) -> None:
    harness = build_studio_harness()
    project = await harness.service.create_project(USER, ProjectCreateRequest(name="Missing"))
    asset = await pending_asset(harness, project.id, AssetSource.MOTIONILE_JOB)

    await processor(harness, tools, tmp_path, QuietEvents(), CountingFrames()).process(asset.id)

    failed = await stored_asset(harness, asset.id)
    assert failed.status == AssetStatus.FAILED.value
    assert failed.error_code == "studio_asset_missing"
