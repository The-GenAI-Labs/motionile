import asyncio
from collections.abc import AsyncIterable, Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.storage import InMemoryStorage
from tests.fakes.studio import StudioHarness, StudioWorld, build_studio_harness, chunks_of
from tests.unit.modules.studio.support import USER, add_clip_request, new_project, ready_asset

from motionile.core.config import RenderSettings
from motionile.core.storage.base import ObjectInfo
from motionile.engine.ffmpeg import FfmpegTools
from motionile.engine.provenance import AiDisclosure
from motionile.modules.media import (
    studio_export_key,
    studio_export_poster_key,
    studio_export_work_key,
    studio_original_key,
)
from motionile.modules.studio import pipeline
from motionile.modules.studio.domain import (
    EXPORT_REFERENCE,
    AssetStatus,
    ExportCheckpoint,
    ExportResolution,
    ExportStatus,
    can_cancel,
)
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.exceptions import StudioExportNotCancellableError
from motionile.modules.studio.export_service import EXPORT_RESERVATION_TTL, StudioExportService
from motionile.modules.studio.pipeline import POSTER_NAME, SIGNED_NAME, ExportRunner, SignedVideo, WorkerConfig
from motionile.modules.studio.schemas import ExportCreateRequest
from motionile.modules.studio.settings import StudioCharging
from motionile.modules.studio.sweeper import Queues, StudioSweeper, SweepTasks

TASKS = SweepTasks(export="studio.run_export", screen="studio.screen_asset", process="studio.process_asset")
STALL = timedelta(minutes=15)


class RecordingQueue:
    def __init__(self) -> None:
        self.deferred: list[UUID] = []

    def defer(self, session: AsyncSession, export_id: UUID) -> None:
        del session
        self.deferred.append(export_id)


class AssetRecordingQueue:
    def __init__(self) -> None:
        self.deferred: list[UUID] = []

    def defer(self, session: AsyncSession, asset_id: UUID) -> None:
        del session
        self.deferred.append(asset_id)


class SilentEvents(StudioEvents):
    def __init__(self) -> None:
        self.changes: list[tuple[UUID, str]] = []

    async def export_changed(self, export_id: UUID, status: str, progress: int, error_code: str | None) -> None:
        del progress, error_code
        self.changes.append((export_id, status))

    async def asset_changed(self, project_id: UUID, asset_id: UUID, status: str) -> None:
        del project_id
        self.changes.append((asset_id, status))


class FakeSigner:
    async def sign(self, source: Path, target: Path, disclosure: AiDisclosure) -> SignedVideo:
        del disclosure
        await asyncio.to_thread(target.write_bytes, b"signed:" + await asyncio.to_thread(source.read_bytes))
        return SignedVideo(b"\x01" * 32, "trusted")

    async def sign_poster(self, source: Path, target: Path, disclosure: AiDisclosure) -> None:
        del disclosure
        await asyncio.to_thread(target.write_bytes, b"signed:" + await asyncio.to_thread(source.read_bytes))


class GuardedStorage(InMemoryStorage):
    def __init__(self, world: StudioWorld) -> None:
        super().__init__()
        self.world = world
        self.violations: list[str] = []

    async def put(
        self,
        key: str,
        chunks: AsyncIterable[bytes],
        *,
        content_type: str,
        metadata: Mapping[str, str] | None = None,
    ) -> ObjectInfo:
        if key.startswith("media/") and "/exports/" in key:
            export = next(iter(self.world.exports.values()))
            if export.status != ExportStatus.COMPLETED.value:
                self.violations.append(key)
        return await super().put(key, chunks, content_type=content_type, metadata=metadata)


async def no_fonts(directory: Path) -> Path:
    await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
    return directory


@pytest.fixture
def fake_encoder(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    async def encode(tools: FfmpegTools, compiled: Any, directory: Path, *, timeout_seconds: float) -> None:
        del tools, directory, timeout_seconds
        calls.append("encode")
        await asyncio.to_thread(Path(compiled.arguments[-1]).write_bytes, b"encoded")

    async def poster(
        tools: FfmpegTools, proxy: Path, output: Path, duration_ms: int, *, timeout_seconds: float
    ) -> None:
        del tools, proxy, duration_ms, timeout_seconds
        await asyncio.to_thread(output.write_bytes, b"jpeg")

    monkeypatch.setattr(pipeline, "run_export", encode)
    monkeypatch.setattr(pipeline, "extract_poster", poster)
    return calls


def runner_for(harness: StudioHarness, tmp_path: Path, events: SilentEvents) -> ExportRunner:
    config = WorkerConfig(FfmpegTools(), tmp_path, 30.0, 60.0, max_attempts=3)
    return ExportRunner(harness.service, events, config, signer=FakeSigner(), fonts=no_fonts)


async def queued_export(harness: StudioHarness) -> tuple[StudioExportService, UUID, UUID]:
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id)
    await harness.storage.put(
        studio_original_key(USER, project.id, asset.id, "mp4"), chunks_of(b"video"), content_type="video/mp4"
    )
    await harness.service.apply_revision(USER, project.id, add_clip_request(project, asset.id))
    service = StudioExportService(harness.service, RecordingQueue(), SilentEvents())
    view = await service.create(USER, project.id, ExportCreateRequest())
    return service, project.id, view.id


def sweeper_for(harness: StudioHarness, export_queue: RecordingQueue, screen: AssetRecordingQueue) -> StudioSweeper:
    return StudioSweeper(
        harness.service,
        SilentEvents(),
        Queues(export=export_queue, screen=screen, process=AssetRecordingQueue()),
        TASKS,
        stall=STALL,
        max_attempts=3,
    )


def test_an_export_cannot_be_cancelled_once_its_output_exists() -> None:
    assert can_cancel(ExportStatus.ENCODING, ExportCheckpoint.ENCODED.value)
    assert not can_cancel(ExportStatus.SIGNING, ExportCheckpoint.SIGNED.value)
    assert not can_cancel(ExportStatus.STORING, ExportCheckpoint.SIGNED.value)
    assert not can_cancel(ExportStatus.STORING, None)
    assert not can_cancel(ExportStatus.COMPLETED, ExportCheckpoint.STORED.value)


@pytest.mark.parametrize(
    ("status", "checkpoint"),
    [(ExportStatus.STORING, ExportCheckpoint.SIGNED), (ExportStatus.SIGNING, ExportCheckpoint.SIGNED)],
)
async def test_cancelling_a_storing_or_signed_export_is_refused(
    status: ExportStatus, checkpoint: ExportCheckpoint
) -> None:
    harness = build_studio_harness()
    service, _, export_id = await queued_export(harness)
    export = harness.world.exports[export_id]
    export.status = status.value
    export.checkpoint = checkpoint.value

    with pytest.raises(StudioExportNotCancellableError):
        await service.cancel(USER, export_id)

    assert export.cancel_requested_at is None
    assert harness.credits.reservations[EXPORT_REFERENCE, export_id].status == "active"


async def test_nothing_reaches_media_before_the_export_is_completed(fake_encoder: list[str], tmp_path: Path) -> None:
    guards: list[GuardedStorage] = []

    def guarded_storage(world: StudioWorld) -> InMemoryStorage:
        guards.append(GuardedStorage(world))
        return guards[0]

    harness = build_studio_harness(guarded_storage)
    guarded = guards[0]
    service, project_id, export_id = await queued_export(harness)
    events = SilentEvents()

    await runner_for(harness, tmp_path, events).run(export_id)

    finished = await service.get(USER, export_id)
    assert finished.status is ExportStatus.COMPLETED
    assert finished.delivered_at is not None
    assert finished.video_url is not None
    assert guarded.violations == []
    assert guarded.objects[studio_export_key(USER, project_id, export_id)].data == b"signed:encoded"
    assert guarded.objects[studio_export_poster_key(USER, project_id, export_id)].data == b"signed:jpeg"
    assert fake_encoder == ["encode"]


async def test_a_completed_export_waits_for_delivery_before_its_url_is_shown() -> None:
    harness = build_studio_harness()
    service, _, export_id = await queued_export(harness)
    export = harness.world.exports[export_id]
    export.status = ExportStatus.COMPLETED.value
    export.checkpoint = ExportCheckpoint.STORED.value
    export.completed_at = harness.world.clock.now()

    view = await service.get(USER, export_id)

    assert view.status is ExportStatus.COMPLETED
    assert view.delivered_at is None
    assert view.video_url is None


async def test_a_rerun_delivers_a_completed_export_that_was_not_delivered(tmp_path: Path) -> None:
    harness = build_studio_harness()
    service, project_id, export_id = await queued_export(harness)
    export = harness.world.exports[export_id]
    export.status = ExportStatus.COMPLETED.value
    export.checkpoint = ExportCheckpoint.STORED.value
    export.completed_at = harness.world.clock.now()
    await harness.storage.put(studio_export_work_key(export_id, SIGNED_NAME), chunks_of(b"mp4"), content_type="v")
    await harness.storage.put(studio_export_work_key(export_id, POSTER_NAME), chunks_of(b"jpg"), content_type="i")

    await runner_for(harness, tmp_path, SilentEvents()).run(export_id)

    assert (await service.get(USER, export_id)).video_url is not None
    assert harness.storage.objects[studio_export_key(USER, project_id, export_id)].data == b"mp4"
    assert not any(key.startswith("work/") for key in harness.storage.objects)


@pytest.mark.parametrize(
    ("status", "checkpoint", "expected"),
    [
        (ExportStatus.STORING, ExportCheckpoint.SIGNED, "committed"),
        (ExportStatus.SIGNING, ExportCheckpoint.SIGNED, "committed"),
        (ExportStatus.ENCODING, None, "released"),
    ],
)
async def test_deleting_a_project_charges_an_export_whose_output_exists(
    status: ExportStatus, checkpoint: ExportCheckpoint | None, expected: str
) -> None:
    harness = build_studio_harness()
    _, project_id, export_id = await queued_export(harness)
    export = harness.world.exports[export_id]
    export.status = status.value
    export.checkpoint = checkpoint.value if checkpoint is not None else None

    await harness.service.delete_project(USER, project_id)

    reservation = harness.credits.reservations[EXPORT_REFERENCE, export_id]
    assert reservation.status == expected
    charged = reservation.charged if expected == "committed" else None
    assert harness.settlement.settled[-1] == (EXPORT_REFERENCE, export_id, charged, expected == "released")


async def test_an_unexpected_error_is_retried_then_fails_the_export_on_the_last_attempt(
    fake_encoder: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = build_studio_harness()
    service, _, export_id = await queued_export(harness)
    del fake_encoder

    async def broken(tools: FfmpegTools, compiled: Any, directory: Path, *, timeout_seconds: float) -> None:
        del tools, compiled, directory, timeout_seconds
        raise OSError("storage went away")

    monkeypatch.setattr(pipeline, "run_export", broken)
    runner = runner_for(harness, tmp_path, SilentEvents())
    for _ in range(2):
        with pytest.raises(OSError, match="storage went away"):
            await runner.run(export_id)
    await runner.run(export_id)

    finished = await service.get(USER, export_id)
    assert finished.status is ExportStatus.FAILED
    assert finished.error_code == "studio_export_failed"
    assert harness.credits.reservations[EXPORT_REFERENCE, export_id].status == "released"


async def test_the_sweeper_redefers_a_lost_queued_export_then_fails_it_at_the_cap() -> None:
    harness = build_studio_harness()
    service, _, export_id = await queued_export(harness)
    queue = RecordingQueue()
    sweeper = sweeper_for(harness, queue, AssetRecordingQueue())

    for _ in range(3):
        harness.world.clock.advance(STALL + timedelta(seconds=1))
        report = await sweeper.sweep_exports()
        assert report.redeferred == 1
    harness.world.clock.advance(STALL + timedelta(seconds=1))
    final = await sweeper.sweep_exports()

    assert queue.deferred == [export_id, export_id, export_id]
    assert final.failed == 1
    finished = await service.get(USER, export_id)
    assert finished.status is ExportStatus.FAILED
    assert finished.error_code == "studio_export_stalled"
    assert harness.credits.reservations[EXPORT_REFERENCE, export_id].status == "released"
    assert harness.settlement.settled[-1] == (EXPORT_REFERENCE, export_id, None, True)


async def test_the_sweeper_leaves_fresh_leased_and_waiting_exports_alone() -> None:
    harness = build_studio_harness()
    _, _, export_id = await queued_export(harness)
    queue = RecordingQueue()
    sweeper = sweeper_for(harness, queue, AssetRecordingQueue())

    assert (await sweeper.sweep_exports()).redeferred == 0
    harness.world.clock.advance(STALL + timedelta(seconds=1))
    harness.world.pending_tasks.add(("studio.run_export", export_id))
    assert (await sweeper.sweep_exports()).redeferred == 0
    harness.world.pending_tasks.clear()
    harness.world.idle = False
    assert (await sweeper.sweep_exports()).redeferred == 0
    assert queue.deferred == []


async def test_the_sweeper_fails_a_stalled_running_export_and_releases_it() -> None:
    harness = build_studio_harness()
    service, _, export_id = await queued_export(harness)
    harness.world.exports[export_id].status = ExportStatus.ENCODING.value
    sweeper = sweeper_for(harness, RecordingQueue(), AssetRecordingQueue())

    harness.world.clock.advance(STALL + timedelta(seconds=1))
    report = await sweeper.sweep_exports()

    assert report.failed == 1
    assert (await service.get(USER, export_id)).error_code == "studio_export_stalled"
    assert harness.credits.reservations[EXPORT_REFERENCE, export_id].status == "released"


async def test_the_sweeper_delivers_a_completed_export_left_undelivered() -> None:
    harness = build_studio_harness()
    service, _, export_id = await queued_export(harness)
    export = harness.world.exports[export_id]
    export.status = ExportStatus.COMPLETED.value
    export.checkpoint = ExportCheckpoint.STORED.value
    export.completed_at = harness.world.clock.now()
    await harness.storage.put(studio_export_work_key(export_id, SIGNED_NAME), chunks_of(b"mp4"), content_type="v")
    await harness.storage.put(studio_export_work_key(export_id, POSTER_NAME), chunks_of(b"jpg"), content_type="i")
    sweeper = sweeper_for(harness, RecordingQueue(), AssetRecordingQueue())

    harness.world.clock.advance(STALL + timedelta(seconds=1))
    report = await sweeper.sweep_exports()

    assert report.delivered == 1
    assert (await service.get(USER, export_id)).video_url is not None


def test_the_price_uses_integer_ceiling_division() -> None:
    charging = StudioCharging(
        agent_turn_credits=2,
        export_base_credits=2,
        export_millicredits_per_second_720p=100,
        export_millicredits_per_second_1080p=333,
    )

    assert charging.export_credits(1, ExportResolution.FULL_HD) == 3
    assert charging.export_credits(3_003_003, ExportResolution.FULL_HD) == 2 + 1000
    assert charging.export_credits(3_003_004, ExportResolution.FULL_HD) == 2 + 1001
    assert charging.export_credits(0, ExportResolution.FULL_HD) == 2


def test_the_export_reservation_outlives_the_default_retries_and_stall_periods() -> None:
    fields = RenderSettings.model_fields
    stage = fields["stage_timeout_seconds"].default
    stall = fields["stall_seconds"].default
    attempts = 3
    worst_case = timedelta(seconds=attempts * (stage * 4 + stall))

    assert worst_case < EXPORT_RESERVATION_TTL


async def test_the_sweeper_redefers_a_stuck_media_item_then_fails_it_and_removes_its_objects() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id)
    asset.status = AssetStatus.PENDING.value
    asset.screened_at = None
    original = studio_original_key(USER, project.id, asset.id, "mp4")
    await harness.storage.put(original, chunks_of(b"video"), content_type="video/mp4")
    screen = AssetRecordingQueue()
    sweeper = sweeper_for(harness, RecordingQueue(), screen)

    for _ in range(3):
        harness.world.clock.advance(STALL + timedelta(seconds=1))
        assert (await sweeper.sweep_assets()).redeferred == 1
    harness.world.pending_tasks.add(("studio.screen_asset", asset.id))
    harness.world.clock.advance(STALL + timedelta(seconds=1))
    assert (await sweeper.sweep_assets()).failed == 0
    harness.world.pending_tasks.clear()
    report = await sweeper.sweep_assets()

    assert screen.deferred == [asset.id, asset.id, asset.id]
    assert report.failed == 1
    assert harness.world.assets[asset.id].status == AssetStatus.FAILED.value
    assert harness.world.assets[asset.id].error_code == "studio_asset_stalled"
    assert original not in harness.storage.objects
