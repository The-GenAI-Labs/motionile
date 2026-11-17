import asyncio
import os
import shutil
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.studio import LIMITS, StudioHarness, build_studio_harness, chunks_of

from motionile.core.errors import AppError
from motionile.core.ids import new_id
from motionile.engine.audio.models import Transcript, WordTiming
from motionile.engine.ffmpeg import FfmpegTools, run_ffmpeg
from motionile.modules.credits import UsageEntry
from motionile.modules.media import (
    studio_asset_media_prefix,
    studio_asset_private_prefix,
    studio_imported_key,
    studio_original_key,
    studio_poster_key,
    studio_proxy_key,
    studio_thumbnails_key,
    studio_transcript_key,
    studio_waveform_key,
)
from motionile.modules.studio.domain import TRANSCRIPT_USAGE_STAGE, AssetSource, AssetStatus, TranscriptStatus
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.models import StudioAsset
from motionile.modules.studio.pipeline import AssetProcessor, AssetScreener, WorkerConfig
from motionile.modules.studio.schemas import ProjectCreateRequest

USER = UUID("01939a5e-0000-7000-8000-0000000000c1")
JOB = UUID("01939a5e-0000-7000-8000-0000000000c2")
RENDITION_KEY = f"media/u/{USER}/renders/01939a5e-0000-7000-8000-0000000000c3/16x9.mp4"
TIMEOUT = 120.0
SAMPLED_FRAMES = 3
BLOCKED_CODE = "child_safety_blocked"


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

    def __init__(self) -> None:
        self.calls = 0

    async def transcribe(self, audio: bytes, filename: str, language: str | None) -> Transcript:
        del filename, language
        assert audio
        self.calls += 1
        return Transcript("Hello there", (WordTiming("Hello", 0, 400), WordTiming("there", 450, 900)))


class CountingFrames:
    def __init__(self, *, refuse: bool = False) -> None:
        self.frames: list[int] = []
        self.refuse = refuse

    async def screen(self, user_id: UUID, asset_id: UUID, frame: bytes) -> None:
        del user_id, asset_id
        self.frames.append(len(frame))
        if self.refuse:
            raise AppError("blocked", code=BLOCKED_CODE)


class OneRendition:
    async def rendition_key(self, session: AsyncSession, user_id: UUID, job_id: UUID, aspect: str) -> str | None:
        del session
        return RENDITION_KEY if (user_id, job_id, aspect) == (USER, JOB, "16:9") else None


class RecordingUsage:
    def __init__(self, harness: StudioHarness) -> None:
        self.harness = harness
        self.entries: list[UsageEntry] = []

    async def record(self, session: AsyncSession, entry: UsageEntry) -> None:
        del session
        self.entries.append(entry)
        self.harness.world.transcribed.append((entry.user_id, entry.audio_ms, self.harness.world.clock.now()))


class RecordingQueue:
    def __init__(self) -> None:
        self.deferred: list[UUID] = []

    def defer(self, session: AsyncSession, asset_id: UUID) -> None:
        del session
        self.deferred.append(asset_id)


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


class Pipeline:
    def __init__(self, harness: StudioHarness, tools: FfmpegTools, work: Path, frames: CountingFrames) -> None:
        self.events = QuietEvents()
        self.queue = RecordingQueue()
        self.transcriber = WordsTranscriber()
        self.usage = RecordingUsage(harness)
        config = WorkerConfig(tools, work, TIMEOUT, TIMEOUT)
        self.screener = AssetScreener(
            harness.service,
            self.events,
            config,
            transcriber=self.transcriber,
            frames=frames,
            renditions=OneRendition(),
            usage=self.usage,
            processing=self.queue,
        )
        self.processor = AssetProcessor(harness.service, self.events, config)

    async def run(self, asset_id: UUID) -> None:
        await self.screener.screen(asset_id)
        for queued in self.queue.deferred:
            await self.processor.process(queued)


async def stored_asset(harness: StudioHarness, asset_id: UUID) -> StudioAsset:
    async with harness.world.transaction() as session:
        asset = await harness.world.store(session).asset_for_task(asset_id)
    assert asset is not None
    return asset


async def upload(harness: StudioHarness, tools: FfmpegTools, tmp_path: Path, name: str) -> tuple[UUID, StudioAsset]:
    project = await harness.service.create_project(USER, ProjectCreateRequest(name=name))
    asset = await pending_asset(harness, project.id, AssetSource.UPLOAD)
    video = await sample_video(tools, tmp_path / f"{name}.mp4")
    await harness.storage.put(
        studio_original_key(USER, project.id, asset.id, "mp4"), chunks_of(video), content_type="video/mp4"
    )
    return project.id, asset


async def test_an_imported_video_is_screened_then_processed_without_writing_private_objects(
    tools: FfmpegTools, tmp_path: Path
) -> None:
    harness = build_studio_harness()
    project = await harness.service.create_project(USER, ProjectCreateRequest(name="Imports"))
    video = await sample_video(tools, tmp_path / "rendition.mp4")
    await harness.storage.put(RENDITION_KEY, chunks_of(video), content_type="video/mp4")
    asset = await pending_asset(harness, project.id, AssetSource.MOTIONILE_JOB)
    frames = CountingFrames()
    pipeline = Pipeline(harness, tools, tmp_path, frames)

    await pipeline.run(asset.id)

    ready = await stored_asset(harness, asset.id)
    assert ready.status == AssetStatus.READY.value
    assert ready.screened_at is not None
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
    assert pipeline.events.changes == [(asset.id, AssetStatus.PROCESSING.value), (asset.id, AssetStatus.READY.value)]
    assert [(entry.stage, entry.key) for entry in pipeline.usage.entries] == [
        (TRANSCRIPT_USAGE_STAGE, f"studio:transcript:{asset.id}")
    ]
    assert abs(pipeline.usage.entries[0].audio_ms - 2000) <= 100
    assert pipeline.usage.entries[0].cost_micros_usd > 0


async def test_an_uploaded_video_has_its_frames_screened_and_only_its_original_is_private(
    tools: FfmpegTools, tmp_path: Path
) -> None:
    harness = build_studio_harness()
    project_id, asset = await upload(harness, tools, tmp_path, "uploads")
    frames = CountingFrames()

    await Pipeline(harness, tools, tmp_path, frames).run(asset.id)

    assert (await stored_asset(harness, asset.id)).status == AssetStatus.READY.value
    assert len(frames.frames) == SAMPLED_FRAMES
    private = [key for key in harness.storage.objects if key.startswith("private/")]
    assert private == [studio_original_key(USER, project_id, asset.id, "mp4")]


async def test_a_refused_frame_fails_the_upload_and_removes_the_original(tools: FfmpegTools, tmp_path: Path) -> None:
    harness = build_studio_harness()
    project_id, asset = await upload(harness, tools, tmp_path, "refused")
    pipeline = Pipeline(harness, tools, tmp_path, CountingFrames(refuse=True))

    await pipeline.run(asset.id)

    failed = await stored_asset(harness, asset.id)
    assert failed.status == AssetStatus.FAILED.value
    assert failed.error_code == BLOCKED_CODE
    assert pipeline.queue.deferred == []
    prefixes = (
        studio_asset_private_prefix(USER, project_id, asset.id),
        studio_asset_media_prefix(USER, project_id, asset.id),
    )
    assert not any(key.startswith(prefixes) for key in harness.storage.objects)


async def test_render_processing_refuses_an_asset_that_was_not_screened(tools: FfmpegTools, tmp_path: Path) -> None:
    harness = build_studio_harness()
    project_id, asset = await upload(harness, tools, tmp_path, "unscreened")
    harness.world.assets[asset.id].status = AssetStatus.PROCESSING.value
    pipeline = Pipeline(harness, tools, tmp_path, CountingFrames())

    await pipeline.processor.process(asset.id)

    assert (await stored_asset(harness, asset.id)).status == AssetStatus.PROCESSING.value
    assert not any(key.startswith("media/") for key in harness.storage.objects)
    assert project_id in harness.world.projects


async def test_the_daily_transcript_allowance_leaves_the_asset_ready_without_a_transcript(
    tools: FfmpegTools, tmp_path: Path
) -> None:
    harness = build_studio_harness()
    _, asset = await upload(harness, tools, tmp_path, "allowance")
    allowance = LIMITS.transcript_daily_seconds_per_user * 1000
    harness.world.transcribed.append((USER, allowance - 500, harness.world.clock.now() - timedelta(minutes=1)))
    pipeline = Pipeline(harness, tools, tmp_path, CountingFrames())

    await pipeline.run(asset.id)

    ready = await stored_asset(harness, asset.id)
    assert ready.status == AssetStatus.READY.value
    assert ready.transcript_status == TranscriptStatus.LIMIT_REACHED.value
    assert pipeline.transcriber.calls == 0
    assert pipeline.usage.entries == []


async def test_an_asset_deleted_while_screening_leaves_no_objects(tools: FfmpegTools, tmp_path: Path) -> None:
    harness = build_studio_harness()
    project_id, asset = await upload(harness, tools, tmp_path, "deleted")

    class DeletingFrames(CountingFrames):
        async def screen(self, user_id: UUID, asset_id: UUID, frame: bytes) -> None:
            await super().screen(user_id, asset_id, frame)
            harness.world.assets.pop(asset_id, None)

    pipeline = Pipeline(harness, tools, tmp_path, DeletingFrames())

    await pipeline.run(asset.id)

    assert pipeline.queue.deferred == []
    assert not any(str(asset.id) in key for key in harness.storage.objects)
    assert project_id in harness.world.projects


async def test_an_import_whose_rendition_is_gone_fails_with_a_code(tools: FfmpegTools, tmp_path: Path) -> None:
    harness = build_studio_harness()
    project = await harness.service.create_project(USER, ProjectCreateRequest(name="Missing"))
    asset = await pending_asset(harness, project.id, AssetSource.MOTIONILE_JOB)

    await Pipeline(harness, tools, tmp_path, CountingFrames()).run(asset.id)

    failed = await stored_asset(harness, asset.id)
    assert failed.status == AssetStatus.FAILED.value
    assert failed.error_code == "studio_asset_missing"
