from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Final, Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.pagination import Cursor
from motionile.engine.studio import TimelineDocument, referenced_assets
from motionile.engine.studio.compile import export_canvas
from motionile.modules.studio.domain import (
    ACTIVE_EXPORT_STATUSES,
    EXPORT_PROGRESS,
    EXPORT_REFERENCE,
    EXPORT_TRANSITIONS,
    AssetStatus,
    ExportResolution,
    ExportSource,
    ExportStatus,
)
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.exceptions import (
    StudioAssetNotReadyError,
    StudioExportInProgressError,
    StudioExportNotCancellableError,
    StudioExportNotFoundError,
    StudioMaxCreditsExceededError,
    StudioProjectEmptyError,
    StudioVersionConflictError,
)
from motionile.modules.studio.models import StudioExport
from motionile.modules.studio.ports import ReservationHook
from motionile.modules.studio.repository import StudioStore
from motionile.modules.studio.schemas import ExportCreateRequest, ExportEstimateView, ExportView
from motionile.modules.studio.service import Listing, StudioService
from motionile.modules.studio.views import document_of, export_view

EXPORT_RESERVATION_TTL: Final = timedelta(days=2)
CANCELLED_MESSAGE: Final = "The export was cancelled."

logger = structlog.get_logger(__name__)


class ExportQueue(Protocol):
    def defer(self, session: AsyncSession, export_id: UUID) -> None: ...


@dataclass(frozen=True, slots=True)
class ExportRequestContext:
    source: ExportSource = ExportSource.WEB
    idempotency_key: str | None = None
    max_credits: int | None = None
    on_reserved: ReservationHook | None = None


class StudioExportService:
    def __init__(self, studio: StudioService, queue: ExportQueue, events: StudioEvents) -> None:
        self._studio = studio
        self._queue = queue
        self._events = events

    async def estimate(self, user_id: UUID, project_id: UUID, resolution: ExportResolution) -> ExportEstimateView:
        async with self._studio.deps.transaction() as session:
            project = await self._studio.owned_project(self._studio.store(session), user_id, project_id)
            document = document_of(project)
            charging = await self._studio.deps.settings.charging(session)
        canvas = export_canvas(document, resolution.value)
        return ExportEstimateView(
            resolution=resolution,
            duration_ms=document.duration_ms,
            width=canvas.width,
            height=canvas.height,
            credits=charging.export_credits(document.duration_ms, resolution) if document.duration_ms > 0 else 0,
        )

    async def create(
        self,
        user_id: UUID,
        project_id: UUID,
        request: ExportCreateRequest,
        context: ExportRequestContext | None = None,
    ) -> ExportView:
        deps = self._studio.deps
        options = context or ExportRequestContext()
        async with deps.transaction() as session:
            await self._studio.require_enabled(session)
            store = self._studio.store(session)
            if options.idempotency_key is not None:
                replayed = await store.export_by_key(user_id, options.idempotency_key)
                if replayed is not None:
                    return await export_view(replayed, deps.urls, deps.url_ttl)
            project = await self._studio.owned_project(store, user_id, project_id, lock=True)
            if request.base_version is not None and request.base_version != project.version:
                raise StudioVersionConflictError(project.version)
            document = document_of(project)
            if document.duration_ms <= 0:
                raise StudioProjectEmptyError
            await self._require_ready_assets(store, user_id, project_id, document)
            if await store.active_exports(user_id, project_id):
                raise StudioExportInProgressError
            charging = await deps.settings.charging(session)
            amount = charging.export_credits(document.duration_ms, request.resolution)
            if options.max_credits is not None and amount > options.max_credits:
                raise StudioMaxCreditsExceededError(extensions={"estimate": amount, "maxCredits": options.max_credits})
            await deps.admission.admit(session, user_id, amount)
            canvas = export_canvas(document, request.resolution.value)
            export = StudioExport(
                id=UUID(deps.new_id()),
                project_id=project_id,
                user_id=user_id,
                project_version=project.version,
                status=ExportStatus.QUEUED.value,
                progress=0,
                resolution=request.resolution.value,
                source=options.source.value,
                duration_ms=document.duration_ms,
                width=canvas.width,
                height=canvas.height,
                document=document.model_dump(mode="json"),
                credits_estimated=amount,
                credits_reserved=amount,
                idempotency_key=options.idempotency_key,
                c2pa_status="unsigned",
            )
            await store.add(export)
            await deps.credits.reserve(session, user_id, amount, EXPORT_REFERENCE, export.id, EXPORT_RESERVATION_TTL)
            if options.on_reserved is not None:
                await options.on_reserved(session, export.id, amount)
            self._queue.defer(session, export.id)
            logger.info("studio.export_queued", export_id=str(export.id), credits=amount, resolution=export.resolution)
            return await export_view(export, deps.urls, deps.url_ttl)

    async def get(self, user_id: UUID, export_id: UUID) -> ExportView:
        deps = self._studio.deps
        async with deps.transaction() as session:
            export = await self._owned(self._studio.store(session), user_id, export_id)
        return await export_view(export, deps.urls, deps.url_ttl)

    async def list_exports(
        self, user_id: UUID, project_id: UUID, cursor: Cursor | None, limit: int
    ) -> Listing[ExportView]:
        deps = self._studio.deps
        async with deps.transaction() as session:
            store = self._studio.store(session)
            await self._studio.owned_project(store, user_id, project_id)
            rows = await store.exports(user_id, project_id, cursor, limit)
        items = [await export_view(row, deps.urls, deps.url_ttl) for row in rows[:limit]]
        last = rows[limit - 1] if len(rows) > limit else None
        return Listing(items, Cursor(last.created_at, last.id) if last is not None else None)

    async def cancel(self, user_id: UUID, export_id: UUID) -> ExportView:
        deps = self._studio.deps
        async with deps.transaction() as session:
            store = self._studio.store(session)
            export = await self._owned(store, user_id, export_id, lock=True)
            status = ExportStatus(export.status)
            if status not in ACTIVE_EXPORT_STATUSES:
                raise StudioExportNotCancellableError
            if status is ExportStatus.QUEUED:
                finished = await finish_export(
                    self._studio, session, export, ExportStatus.CANCELLED, error_code=None, message=CANCELLED_MESSAGE
                )
                export = finished or export
            else:
                saved = await store.save_export(export.id, {"cancel_requested_at": deps.clock.now()})
                export = saved or export
        await self._events.export_changed(export.id, export.status, export.progress, export.error_code)
        return await export_view(export, deps.urls, deps.url_ttl)

    async def _owned(self, store: StudioStore, user_id: UUID, export_id: UUID, *, lock: bool = False) -> StudioExport:
        export = await store.export(user_id, export_id, lock=lock)
        if export is None:
            raise StudioExportNotFoundError
        return export

    @staticmethod
    async def _require_ready_assets(
        store: StudioStore, user_id: UUID, project_id: UUID, document: TimelineDocument
    ) -> None:
        ready = {
            str(asset.id)
            for asset in await store.assets(user_id, project_id)
            if asset.status == AssetStatus.READY.value
        }
        if not referenced_assets(document) <= ready:
            raise StudioAssetNotReadyError


async def finish_export(  # noqa: PLR0913
    studio: StudioService,
    session: AsyncSession,
    export: StudioExport,
    target: ExportStatus,
    *,
    error_code: str | None,
    message: str | None,
    extra: dict[str, Any] | None = None,
) -> StudioExport | None:
    deps = studio.deps
    store = studio.store(session)
    values: dict[str, Any] = {
        "progress": EXPORT_PROGRESS[target],
        "completed_at": deps.clock.now(),
        "error_code": error_code,
        "error_message": message[:500] if message is not None else None,
        **(extra or {}),
    }
    sources = [status for status in ACTIVE_EXPORT_STATUSES if target in EXPORT_TRANSITIONS[status]]
    moved = await store.move_export(export.id, sources, target, values)
    if moved is None:
        return None
    if target is ExportStatus.COMPLETED:
        charging = await deps.settings.charging(session)
        amount = min(
            charging.export_credits(moved.duration_ms, ExportResolution(moved.resolution)), moved.credits_reserved
        )
        charged = await deps.credits.commit(session, moved.user_id, EXPORT_REFERENCE, moved.id, amount)
        moved = await store.save_export(moved.id, {"credits_charged": charged}) or moved
        await deps.settlement.settle(session, EXPORT_REFERENCE, moved.id, charged=charged, released=False)
    else:
        await deps.credits.release(session, moved.user_id, EXPORT_REFERENCE, moved.id)
        moved = await store.save_export(moved.id, {"credits_charged": 0}) or moved
        await deps.settlement.settle(session, EXPORT_REFERENCE, moved.id, charged=None, released=True)
    logger.info("studio.export_finished", export_id=str(moved.id), status=moved.status, error_code=error_code)
    return moved
