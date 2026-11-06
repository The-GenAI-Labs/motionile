from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from typing import Final, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.media_ports import SceneMediaResolver
from motionile.engine.ai.ports import JobSnapshot, MediaInventory, SceneMediaRecord, SceneMediaStatus
from motionile.engine.ai.storyboard_v3 import MediaRequest, SceneV3
from motionile.engine.ai.storyboards import read_storyboard
from motionile.engine.media import MediaSource, SceneAssetRef
from motionile.engine.media.resolve import MediaJob, MediaResolver
from motionile.modules.generation.pipeline_repository import SceneMediaRow, SceneSeed, SqlPipelineRepository
from motionile.modules.media import MediaDisclosureCounts, SceneMediaOutcome, SceneMediaService, SceneScope

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type ResolverBuilder = Callable[[int], Awaitable[MediaResolver]]

STATUSES: Final[Mapping[str, SceneMediaStatus]] = {
    "pending": "pending",
    "ready": "ready",
    "fallback": "fallback",
    "removed": "removed",
}


class MediaServicePort(Protocol):
    async def resolve_scene(
        self, scope: SceneScope, requests: Sequence[MediaRequest], job: MediaJob, resolver: MediaResolver
    ) -> list[SceneMediaOutcome]: ...

    async def ready_assets(self, user_id: UUID, job_id: UUID) -> list[SceneAssetRef]: ...

    async def generated_images(self, user_id: UUID, job_id: UUID) -> int: ...

    async def disclosure_counts(self, user_id: UUID, job_id: UUID) -> MediaDisclosureCounts: ...

    async def credits(self, user_id: UUID, job_id: UUID) -> list[str]: ...


class SceneMediaServicePort:
    def __init__(self, service: SceneMediaService) -> None:
        self._service = service

    async def resolve_scene(
        self, scope: SceneScope, requests: Sequence[MediaRequest], job: MediaJob, resolver: MediaResolver
    ) -> list[SceneMediaOutcome]:
        return await self._service.resolve_scene(scope, requests, job, resolver)

    async def ready_assets(self, user_id: UUID, job_id: UUID) -> list[SceneAssetRef]:
        return await self._service.ready_assets(user_id, job_id)

    async def generated_images(self, user_id: UUID, job_id: UUID) -> int:
        return await self._service.generated_images(user_id, job_id)

    async def disclosure_counts(self, user_id: UUID, job_id: UUID) -> MediaDisclosureCounts:
        return await self._service.disclosure_counts(user_id, job_id)

    async def credits(self, user_id: UUID, job_id: UUID) -> list[str]:
        return list((await self._service.job_media(user_id, job_id)).credits)


def record_of(scene_id: str, outcome: SceneMediaOutcome) -> SceneMediaRecord:
    provenance = outcome.provenance
    return SceneMediaRecord(
        scene_id=scene_id,
        request_key=outcome.request_id,
        status=STATUSES.get(outcome.status, "fallback"),
        asset=outcome.asset,
        source=provenance.source if provenance is not None else None,
        failure_code=outcome.failure_code,
        generated_images=outcome.generated_images,
    )


def inventory_records(rows: Sequence[SceneMediaRow], refs: Sequence[SceneAssetRef]) -> tuple[SceneMediaRecord, ...]:
    by_asset = {ref.asset_id: ref for ref in refs}
    records: list[SceneMediaRecord] = []
    for row in rows:
        main_id = row.sequence_asset_id or row.asset_id
        asset = by_asset.get(main_id) if main_id is not None and row.status == "ready" else None
        status = STATUSES.get(row.status, "fallback")
        records.append(
            SceneMediaRecord(
                scene_id=row.scene_key,
                request_key=row.request_key,
                status=status if status != "ready" or asset is not None else "fallback",
                asset=asset,
                source=MediaSource(row.source) if row.source is not None else None,
                failure_code=row.failure_code,
            )
        )
    return tuple(records)


def scene_seeds(content: object) -> list[SceneSeed]:
    storyboard = read_storyboard(content)
    return [
        SceneSeed(
            scene_key=scene.id,
            position=scene.position,
            narration=scene.narration,
            visual_brief=scene.visual_brief,
            target_duration_ms=scene.target_duration_ms,
        )
        for scene in storyboard.scenes
    ]


class JobSceneResolver:
    def __init__(
        self, service: MediaServicePort, resolver: MediaResolver, job: JobSnapshot, scene_ids: Mapping[str, UUID]
    ) -> None:
        self._service = service
        self._resolver = resolver
        self._job = job
        self._scene_ids = scene_ids

    async def resolve_scene(self, scene: SceneV3, job: MediaJob) -> list[SceneMediaRecord]:
        scene_db_id = self._scene_ids.get(scene.id)
        if scene_db_id is None or not scene.media_requests:
            return []
        scope = SceneScope(self._job.user_id, self._job.id, scene_db_id, scene.id)
        outcomes = await self._service.resolve_scene(scope, scene.media_requests, job, self._resolver)
        return [record_of(scene.id, outcome) for outcome in outcomes]


class PipelineSceneMedia:
    def __init__(
        self,
        transaction: Transaction,
        service: MediaServicePort,
        build_resolver: ResolverBuilder,
        repository: Callable[[AsyncSession], SqlPipelineRepository] = SqlPipelineRepository,
    ) -> None:
        self._transaction = transaction
        self._service = service
        self._build_resolver = build_resolver
        self._repository = repository

    async def prepare(self, job: JobSnapshot) -> None:
        async with self._transaction() as session:
            repo = self._repository(session)
            board = await repo.latest_approved_storyboard(job.id)
            if board is None:
                return
            await repo.seed_scenes(board.id, scene_seeds(board.content))

    async def _scene_ids(self, job: JobSnapshot) -> dict[str, UUID]:
        async with self._transaction() as session:
            repo = self._repository(session)
            board = await repo.latest_approved_storyboard(job.id)
            return await repo.scene_keys(board.id) if board is not None else {}

    async def resolver(self, job: JobSnapshot) -> SceneMediaResolver:
        used = await self._service.generated_images(job.user_id, job.id)
        resolver = await self._build_resolver(max(job.options.generated_images_reserved - used, 0))
        return JobSceneResolver(self._service, resolver, job, await self._scene_ids(job))

    async def inventory(self, job: JobSnapshot) -> MediaInventory:
        async with self._transaction() as session:
            repo = self._repository(session)
            board = await repo.latest_approved_storyboard(job.id)
            rows = await repo.scene_media_rows(board.id, job.user_id) if board is not None else []
        if not rows:
            return MediaInventory()
        refs = await self._service.ready_assets(job.user_id, job.id)
        counts = await self._service.disclosure_counts(job.user_id, job.id)
        return MediaInventory(
            records=inventory_records(rows, refs),
            credits=tuple(await self._service.credits(job.user_id, job.id)),
            photographic_generated_images=counts.photographic_generated_images,
            generated_clips=counts.generated_clips,
            generated_images=await self._service.generated_images(job.user_id, job.id),
        )
