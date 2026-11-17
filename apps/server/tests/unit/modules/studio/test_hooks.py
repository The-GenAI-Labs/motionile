from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.storage import InMemoryStorage
from tests.fakes.studio import StudioHarness, build_studio_harness, chunks_of
from tests.unit.modules.studio.support import OTHER, USER, add_clip_request, new_project, ready_asset

from motionile.core.resources import Resources
from motionile.modules.media import studio_export_work_key, studio_original_key, studio_proxy_key
from motionile.modules.studio import hooks
from motionile.modules.studio.domain import EXPORT_REFERENCE
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.export_service import StudioExportService
from motionile.modules.studio.schemas import ExportCreateRequest
from motionile.modules.studio.service import StudioService
from motionile.modules.users import purge_registry


@dataclass
class StorageOnly:
    storage: InMemoryStorage


class NoQueue:
    def defer(self, session: AsyncSession, export_id: UUID) -> None:
        del session, export_id


class QuietEvents(StudioEvents):
    def __init__(self) -> None:
        pass

    async def export_changed(self, export_id: UUID, status: str, progress: int, error_code: str | None) -> None:
        del export_id, status, progress, error_code

    async def asset_changed(self, project_id: UUID, asset_id: UUID, status: str) -> None:
        del project_id, asset_id, status


def wire(harness: StudioHarness, monkeypatch: pytest.MonkeyPatch) -> Resources:
    def service_for(resources: Resources) -> StudioService:
        del resources
        return harness.service

    monkeypatch.setattr(hooks, "SqlStudioRepository", harness.world.store)
    monkeypatch.setattr(hooks, "studio_service_for", service_for)
    return cast("Resources", StorageOnly(harness.storage))


def test_the_purge_hook_is_registered_with_the_users_registry() -> None:
    assert hooks.HOOK_NAME in purge_registry.names()


async def test_the_purge_removes_every_project_and_its_objects_and_releases_active_exports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = build_studio_harness()
    resources = wire(harness, monkeypatch)
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id)
    await harness.service.apply_revision(USER, project.id, add_clip_request(project, asset.id))
    exports = StudioExportService(harness.service, NoQueue(), QuietEvents())
    export = await exports.create(USER, project.id, ExportCreateRequest())
    kept = await new_project(harness, OTHER, name="Not mine")
    owned_keys = [
        studio_original_key(USER, project.id, asset.id, "mp4"),
        studio_proxy_key(USER, project.id, asset.id, "mp4"),
        studio_export_work_key(export.id, "encoded.mp4"),
    ]
    foreign_key = studio_original_key(OTHER, kept.id, asset.id, "mp4")
    for key in [*owned_keys, foreign_key]:
        await harness.storage.put(key, chunks_of(b"x"), content_type="video/mp4")

    async with harness.world.transaction() as session:
        await hooks.purge_user_studio(resources, session, USER)

    assert set(harness.world.projects) == {kept.id}
    assert not set(owned_keys) & set(harness.storage.objects)
    assert foreign_key in harness.storage.objects
    assert harness.credits.reservations[EXPORT_REFERENCE, export.id].status == "released"
    assert harness.settlement.settled == [(EXPORT_REFERENCE, export.id, None, True)]


async def test_the_data_export_lists_the_users_projects_only(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = build_studio_harness()
    wire(harness, monkeypatch)
    project = await new_project(harness)
    await ready_asset(harness, project.id)
    await new_project(harness, OTHER, name="Not mine")

    async with harness.world.transaction() as session:
        records = cast("list[dict[str, Any]]", await hooks.export_user_studio(session, USER))

    assert [record["id"] for record in records] == [str(project.id)]
    assert records[0]["document"]["schema"] == "studio-timeline@1"
    assert len(records[0]["assets"]) == 1
