from dataclasses import dataclass, field, replace
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.studio import LIMITS, StudioHarness, build_studio_harness, chunks_of
from tests.unit.modules.studio.support import USER, new_project

from motionile.engine.ffmpeg import MediaProbe
from motionile.modules.media import (
    studio_imported_key,
    studio_poster_key,
    studio_proxy_key,
    studio_transcript_key,
)
from motionile.modules.studio.asset_service import ImportableVideo, StudioAssetService
from motionile.modules.studio.domain import AssetSource, AssetStatus, TranscriptStatus
from motionile.modules.studio.exceptions import StudioDailyAssetLimitError
from motionile.modules.studio.models import StudioAsset
from motionile.modules.studio.schemas import JobImportRequest

JOB = UUID("01939a5e-0000-7000-8000-0000000000d1")


class NoScanner:
    async def scan(self, user_id: UUID, data: bytes) -> None:
        del user_id, data


class NoProber:
    async def probe(self, data: bytes) -> MediaProbe:
        del data
        raise AssertionError("imports are never probed in the API")


class OneVideo:
    async def importable(
        self, session: AsyncSession, user_id: UUID, job_id: UUID, aspect: str | None, fallback: str
    ) -> ImportableVideo:
        del session, user_id, aspect
        return ImportableVideo(job_id, "Launch video", fallback, "ai_assisted")


@dataclass
class RecordingQueue:
    deferred: list[UUID] = field(default_factory=list[UUID])

    def defer(self, session: AsyncSession, asset_id: UUID) -> None:
        del session
        self.deferred.append(asset_id)


@dataclass
class CountingQuota:
    taken: dict[UUID, int] = field(default_factory=dict[UUID, int])

    async def take(self, user_id: UUID, limit: int) -> None:
        self.taken[user_id] = self.taken.get(user_id, 0) + 1
        if self.taken[user_id] > limit:
            raise StudioDailyAssetLimitError(extensions={"limit": limit})


def assets_for(harness: StudioHarness) -> tuple[StudioAssetService, RecordingQueue, CountingQuota]:
    queue = RecordingQueue()
    quota = CountingQuota()
    service = StudioAssetService(
        harness.service, scanner=NoScanner(), prober=NoProber(), videos=OneVideo(), queue=queue, quota=quota
    )
    return service, queue, quota


async def processed_import(harness: StudioHarness, project_id: UUID) -> StudioAsset:
    asset = StudioAsset(
        project_id=project_id,
        user_id=USER,
        source=AssetSource.MOTIONILE_JOB.value,
        source_job_id=JOB,
        source_aspect="16:9",
        kind="video",
        status=AssetStatus.READY.value,
        label="Launch video",
        original_extension="mp4",
        original_size_bytes=10,
        duration_ms=4000,
        width=1280,
        height=720,
        has_audio=True,
        proxy_extension="mp4",
        thumbnail_count=4,
        transcript_status=TranscriptStatus.READY.value,
        ai_disclosure="ai_assisted",
        screened_at=harness.world.clock.now(),
        processed_at=harness.world.clock.now(),
    )
    async with harness.world.transaction() as session:
        await harness.world.store(session).add(asset)
    for key in (
        studio_imported_key(USER, project_id, asset.id, "mp4"),
        studio_proxy_key(USER, project_id, asset.id, "mp4"),
        studio_poster_key(USER, project_id, asset.id),
        studio_transcript_key(USER, project_id, asset.id),
    ):
        await harness.storage.put(key, chunks_of(key.encode()), content_type="application/octet-stream")
    return asset


async def test_an_import_waits_for_screening_on_a_non_render_queue() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    service, queue, quota = assets_for(harness)

    view = await service.import_job(USER, project.id, JobImportRequest(job_id=JOB))

    assert view.status is AssetStatus.PENDING
    assert queue.deferred == [view.id]
    assert quota.taken == {USER: 1}


async def test_uploads_and_imports_share_a_daily_allowance_that_deleting_does_not_restore() -> None:
    harness = build_studio_harness()
    harness.settings.limits_value = replace(LIMITS, max_assets_per_user_per_day=1)
    project = await new_project(harness)
    service, _, _ = assets_for(harness)
    first = await service.import_job(USER, project.id, JobImportRequest(job_id=JOB))
    await service.delete_asset(USER, project.id, first.id)

    with pytest.raises(StudioDailyAssetLimitError) as raised:
        await service.import_job(USER, project.id, JobImportRequest(job_id=JOB))

    assert raised.value.code == "studio_daily_asset_limit_reached"
    assert raised.value.extensions["limit"] == 1


async def test_an_already_processed_rendition_is_reused_without_processing() -> None:
    harness = build_studio_harness()
    first = await new_project(harness)
    processed = await processed_import(harness, first.id)
    second = await new_project(harness, name="Second film")
    service, queue, _ = assets_for(harness)

    view = await service.import_job(USER, second.id, JobImportRequest(job_id=JOB))

    assert view.status is AssetStatus.READY
    assert view.transcript is TranscriptStatus.READY
    assert queue.deferred == []
    copied = harness.storage.objects[studio_proxy_key(USER, second.id, view.id, "mp4")]
    assert copied.data == studio_proxy_key(USER, first.id, processed.id, "mp4").encode()
    assert studio_transcript_key(USER, second.id, view.id) in harness.storage.objects
    assert harness.world.assets[view.id].screened_at is not None


async def test_a_reuse_without_its_proxy_falls_back_to_processing() -> None:
    harness = build_studio_harness()
    first = await new_project(harness)
    processed = await processed_import(harness, first.id)
    del harness.storage.objects[studio_proxy_key(USER, first.id, processed.id, "mp4")]
    service, queue, _ = assets_for(harness)

    view = await service.import_job(USER, first.id, JobImportRequest(job_id=JOB))

    assert view.status is AssetStatus.PENDING
    assert queue.deferred == [view.id]
    assert not any(str(view.id) in key for key in harness.storage.objects)
