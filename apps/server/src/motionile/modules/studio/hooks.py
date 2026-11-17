from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.generation import DailyUsage, daily_usage_sources
from motionile.modules.media import studio_export_work_prefix, studio_media_prefix, studio_private_prefix
from motionile.modules.studio.charges import settle_removed_export
from motionile.modules.studio.factory import studio_service_for
from motionile.modules.studio.models import StudioAsset, StudioExport, StudioProject
from motionile.modules.studio.repository import SqlStudioRepository
from motionile.modules.users import export_registry, purge_registry

HOOK_NAME: Final = "studio"


def stamp(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def asset_record(asset: StudioAsset) -> dict[str, Any]:
    return {
        "id": str(asset.id),
        "kind": asset.kind,
        "source": asset.source,
        "status": asset.status,
        "label": asset.label,
        "duration_ms": asset.duration_ms,
        "created_at": asset.created_at.isoformat(),
    }


def export_record(export: StudioExport) -> dict[str, Any]:
    return {
        "id": str(export.id),
        "status": export.status,
        "resolution": export.resolution,
        "duration_ms": export.duration_ms,
        "credits_charged": export.credits_charged,
        "created_at": export.created_at.isoformat(),
        "completed_at": stamp(export.completed_at),
    }


def project_record(project: StudioProject, assets: list[StudioAsset], exports: list[StudioExport]) -> dict[str, Any]:
    return {
        "id": str(project.id),
        "name": project.name,
        "version": project.version,
        "document": project.document,
        "assets": [asset_record(asset) for asset in assets],
        "exports": [export_record(export) for export in exports],
        "created_at": project.created_at.isoformat(),
        "updated_at": project.updated_at.isoformat(),
    }


async def export_user_studio(session: AsyncSession, user_id: UUID) -> object:
    store = SqlStudioRepository(session)
    records: list[dict[str, Any]] = []
    for project in await store.all_projects(user_id):
        assets = await store.assets(user_id, project.id)
        exports = await store.exports(user_id, project.id, None, 1_000)
        records.append(project_record(project, assets, exports))
    return records


async def purge_user_studio(resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    studio = studio_service_for(resources)
    store = SqlStudioRepository(session)
    for export in await store.active_exports(user_id, None):
        await settle_removed_export(studio.deps, session, export)
    for project in await store.all_projects(user_id):
        exports = await store.exports(user_id, project.id, None, 1_000)
        await resources.storage.delete_prefix(studio_media_prefix(user_id, project.id))
        await resources.storage.delete_prefix(studio_private_prefix(user_id, project.id))
        for export in exports:
            await resources.storage.delete_prefix(studio_export_work_prefix(export.id))
        await store.delete_project(user_id, project.id)


async def daily_studio_usage(session: AsyncSession, user_id: UUID, since: datetime) -> DailyUsage:
    spend = await SqlStudioRepository(session).daily_spend(user_id, since)
    return DailyUsage(jobs=spend.exports, credits=spend.credits)


def register_hooks() -> None:
    purge_registry.register(HOOK_NAME, purge_user_studio)
    export_registry.register(HOOK_NAME, export_user_studio)
    daily_usage_sources.register(HOOK_NAME, daily_studio_usage)
