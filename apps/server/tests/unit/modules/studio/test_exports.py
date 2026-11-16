import asyncio
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.studio import StudioHarness, build_studio_harness, chunks_of
from tests.unit.modules.studio.support import OTHER, USER, add_clip_request, new_project, ready_asset

from motionile.core.errors import AppError, ForbiddenError
from motionile.engine.ffmpeg import FfmpegError, FfmpegTools
from motionile.engine.provenance import AiDisclosure
from motionile.modules.media import (
    studio_export_key,
    studio_export_poster_key,
    studio_export_work_key,
    studio_imported_key,
    studio_original_key,
)
from motionile.modules.studio import pipeline
from motionile.modules.studio.domain import EXPORT_REFERENCE, ExportCheckpoint, ExportResolution, ExportStatus
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.exceptions import (
    StudioExportInProgressError,
    StudioExportNotCancellableError,
    StudioExportNotFoundError,
    StudioMaxCreditsExceededError,
    StudioProjectEmptyError,
)
from motionile.modules.studio.export_service import ExportRequestContext, StudioExportService
from motionile.modules.studio.pipeline import ExportRunner, SignedVideo, WorkerConfig
from motionile.modules.studio.schemas import ExportCreateRequest


class RecordingQueue:
    def __init__(self) -> None:
        self.deferred: list[UUID] = []

    def defer(self, session: AsyncSession, export_id: UUID) -> None:
        del session
        self.deferred.append(export_id)


class SilentEvents(StudioEvents):
    def __init__(self) -> None:
        self.changes: list[tuple[UUID, str]] = []

    async def export_changed(self, export_id: UUID, status: str, progress: int, error_code: str | None) -> None:
        del progress, error_code
        self.changes.append((export_id, status))

    async def asset_changed(self, project_id: UUID, asset_id: UUID, status: str) -> None:
        del project_id, asset_id, status


async def project_with_clip(harness: StudioHarness, duration: int = 10_000) -> tuple[UUID, int]:
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id, duration_ms=max(duration, 10_000))
    await harness.storage.put(
        studio_original_key(USER, project.id, asset.id, "mp4"), chunks_of(b"video"), content_type="video/mp4"
    )
    result = await harness.service.apply_revision(
        USER, project.id, add_clip_request(project, asset.id, duration=duration)
    )
    return project.id, result.project.version


def exports(harness: StudioHarness) -> tuple[StudioExportService, RecordingQueue, SilentEvents]:
    queue = RecordingQueue()
    events = SilentEvents()
    return StudioExportService(harness.service, queue, events), queue, events


async def test_an_export_reserves_the_formula_and_is_queued() -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness)
    service, queue, _ = exports(harness)

    view = await service.create(USER, project_id, ExportCreateRequest(resolution=ExportResolution.FULL_HD))

    assert view.status is ExportStatus.QUEUED
    assert view.credits_reserved == 2 + 2
    assert (view.width, view.height) == (1920, 1080)
    assert queue.deferred == [view.id]
    assert harness.credits.reservations[EXPORT_REFERENCE, view.id].amount == 4
    assert harness.admission.admitted == [(USER, 4)]


async def test_the_estimate_matches_the_reservation() -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness, duration=30_000)
    service, _, _ = exports(harness)

    estimate = await service.estimate(USER, project_id, ExportResolution.HD)
    view = await service.create(USER, project_id, ExportCreateRequest(resolution=ExportResolution.HD))

    assert estimate.credits == view.credits_reserved == 2 + 3
    assert (estimate.width, estimate.height) == (1280, 720)


async def test_the_same_idempotency_key_returns_the_same_export() -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness)
    service, queue, _ = exports(harness)
    context = ExportRequestContext(idempotency_key="export-1")

    first = await service.create(USER, project_id, ExportCreateRequest(), context)
    second = await service.create(USER, project_id, ExportCreateRequest(), context)

    assert first.id == second.id
    assert len(queue.deferred) == 1
    assert len(harness.credits.reservations) == 1


async def test_an_empty_timeline_cannot_be_exported() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    service, _, _ = exports(harness)

    with pytest.raises(StudioProjectEmptyError):
        await service.create(USER, project.id, ExportCreateRequest())


async def test_only_one_export_per_project_runs_at_a_time() -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness)
    service, _, _ = exports(harness)
    await service.create(USER, project_id, ExportCreateRequest())

    with pytest.raises(StudioExportInProgressError):
        await service.create(USER, project_id, ExportCreateRequest())


async def test_max_credits_and_admission_refuse_before_anything_is_reserved() -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness)
    service, queue, _ = exports(harness)

    with pytest.raises(StudioMaxCreditsExceededError):
        await service.create(USER, project_id, ExportCreateRequest(), ExportRequestContext(max_credits=1))
    harness.admission.refusal = ForbiddenError(code="account_limited")
    with pytest.raises(AppError) as raised:
        await service.create(USER, project_id, ExportCreateRequest())

    assert raised.value.code == "account_limited"
    assert harness.credits.reservations == {}
    assert queue.deferred == []
    assert harness.world.exports == {}


async def test_the_reservation_hook_runs_in_the_reserving_transaction() -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness)
    service, _, _ = exports(harness)
    hooked: list[tuple[UUID, int]] = []

    async def on_reserved(session: AsyncSession, reference_id: UUID, amount: int) -> None:
        del session
        hooked.append((reference_id, amount))

    view = await service.create(USER, project_id, ExportCreateRequest(), ExportRequestContext(on_reserved=on_reserved))

    assert hooked == [(view.id, 4)]


async def test_another_user_cannot_see_or_cancel_an_export() -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness)
    service, _, _ = exports(harness)
    view = await service.create(USER, project_id, ExportCreateRequest())

    with pytest.raises(StudioExportNotFoundError):
        await service.get(OTHER, view.id)
    with pytest.raises(StudioExportNotFoundError):
        await service.cancel(OTHER, view.id)


async def test_cancelling_a_queued_export_releases_its_credits() -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness)
    service, _, events = exports(harness)
    view = await service.create(USER, project_id, ExportCreateRequest())

    cancelled = await service.cancel(USER, view.id)

    assert cancelled.status is ExportStatus.CANCELLED
    assert harness.credits.reservations[EXPORT_REFERENCE, view.id].status == "released"
    assert harness.settlement.settled == [(EXPORT_REFERENCE, view.id, None, True)]
    assert events.changes == [(view.id, "cancelled")]
    with pytest.raises(StudioExportNotCancellableError):
        await service.cancel(USER, view.id)


class FakeSigner:
    def __init__(self) -> None:
        self.calls: list[AiDisclosure] = []
        self.posters: list[AiDisclosure] = []

    async def sign(self, source: Path, target: Path, disclosure: AiDisclosure) -> SignedVideo:
        self.calls.append(disclosure)
        original = await asyncio.to_thread(source.read_bytes)
        await asyncio.to_thread(target.write_bytes, b"signed:" + original)
        return SignedVideo(b"\x01" * 32, "trusted")

    async def sign_poster(self, source: Path, target: Path, disclosure: AiDisclosure) -> None:
        self.posters.append(disclosure)
        await asyncio.to_thread(target.write_bytes, b"signed:" + await asyncio.to_thread(source.read_bytes))


async def no_fonts(directory: Path) -> Path:
    await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
    return directory


def runner(harness: StudioHarness, tmp_path: Path, events: SilentEvents, signer: FakeSigner) -> ExportRunner:
    config = WorkerConfig(FfmpegTools(), tmp_path, 30.0, 60.0)
    return ExportRunner(harness.service, events, config, signer=signer, fonts=no_fonts)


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


async def test_a_completed_export_is_signed_stored_and_charged(fake_encoder: list[str], tmp_path: Path) -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness)
    service, _, events = exports(harness)
    signer = FakeSigner()
    view = await service.create(USER, project_id, ExportCreateRequest())

    await runner(harness, tmp_path, events, signer).run(view.id)

    finished = await service.get(USER, view.id)
    assert finished.status is ExportStatus.COMPLETED
    assert finished.credits_charged == 4
    assert finished.content_credentials.status == "verified"
    assert finished.ai_disclosure == "ai_assisted"
    assert finished.video_url is not None
    stored = harness.storage.objects[studio_export_key(USER, project_id, view.id)]
    assert stored.data == b"signed:encoded"
    poster = harness.storage.objects[studio_export_poster_key(USER, project_id, view.id)]
    assert poster.data == b"signed:jpeg"
    assert signer.posters == [AiDisclosure.AI_ASSISTED]
    assert not any(key.startswith("work/studio-exports/") for key in harness.storage.objects)
    assert harness.settlement.settled == [(EXPORT_REFERENCE, view.id, 4, False)]
    assert [status for _, status in events.changes] == ["preparing", "encoding", "signing", "storing", "completed"]
    assert fake_encoder == ["encode"]


async def test_a_retried_export_resumes_after_its_last_checkpoint(fake_encoder: list[str], tmp_path: Path) -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness)
    service, _, events = exports(harness)
    view = await service.create(USER, project_id, ExportCreateRequest())
    export = harness.world.exports[view.id]
    export.status = ExportStatus.ENCODING.value
    export.checkpoint = ExportCheckpoint.ENCODED.value
    export.ai_disclosure = "ai_assisted"
    await harness.storage.put(
        studio_export_work_key(view.id, "encoded.mp4"), chunks_of(b"earlier"), content_type="video/mp4"
    )

    await runner(harness, tmp_path, events, FakeSigner()).run(view.id)

    assert fake_encoder == []
    assert harness.storage.objects[studio_export_key(USER, project_id, view.id)].data == b"signed:earlier"
    assert (await service.get(USER, view.id)).status is ExportStatus.COMPLETED


async def test_an_encoding_failure_fails_the_export_and_releases_credits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness)
    service, _, events = exports(harness)
    view = await service.create(USER, project_id, ExportCreateRequest())

    async def broken(tools: FfmpegTools, compiled: Any, directory: Path, *, timeout_seconds: float) -> None:
        del tools, compiled, directory, timeout_seconds
        raise FfmpegError("boom")

    monkeypatch.setattr(pipeline, "run_export", broken)

    await runner(harness, tmp_path, events, FakeSigner()).run(view.id)

    failed = await service.get(USER, view.id)
    assert failed.status is ExportStatus.FAILED
    assert failed.error_code == "studio_export_encode_failed"
    assert failed.credits_charged == 0
    assert harness.credits.reservations[EXPORT_REFERENCE, view.id].status == "released"
    assert harness.settlement.settled == [(EXPORT_REFERENCE, view.id, None, True)]


async def test_a_cancel_request_stops_a_running_export(fake_encoder: list[str], tmp_path: Path) -> None:
    harness = build_studio_harness()
    project_id, _ = await project_with_clip(harness)
    service, _, events = exports(harness)
    view = await service.create(USER, project_id, ExportCreateRequest())
    harness.world.exports[view.id].status = ExportStatus.PREPARING.value
    await service.cancel(USER, view.id)

    await runner(harness, tmp_path, events, FakeSigner()).run(view.id)

    cancelled = await service.get(USER, view.id)
    assert cancelled.status is ExportStatus.CANCELLED
    assert harness.credits.reservations[EXPORT_REFERENCE, view.id].status == "released"
    assert fake_encoder == []


async def test_a_realistic_synthetic_import_is_disclosed_as_such(fake_encoder: list[str], tmp_path: Path) -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id, disclosure="realistic_synthetic")
    await harness.storage.put(
        studio_imported_key(USER, project.id, asset.id, "mp4"), chunks_of(b"video"), content_type="video/mp4"
    )
    await harness.service.apply_revision(USER, project.id, add_clip_request(project, asset.id))
    service, _, events = exports(harness)
    signer = FakeSigner()
    view = await service.create(USER, project.id, ExportCreateRequest())

    await runner(harness, tmp_path, events, signer).run(view.id)

    assert signer.calls == [AiDisclosure.REALISTIC_SYNTHETIC]
    assert signer.posters == [AiDisclosure.REALISTIC_SYNTHETIC]
    assert fake_encoder == ["encode"]
