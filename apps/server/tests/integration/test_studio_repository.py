from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.engine.studio import empty_document
from motionile.modules.studio.domain import ExportStatus
from motionile.modules.studio.models import StudioAsset, StudioExport, StudioProject, StudioRevision
from motionile.modules.studio.repository import SqlStudioRepository

TRACKS = ("018f0000-0000-7000-8000-0000000000f1", "018f0000-0000-7000-8000-0000000000f2")


async def make_user(session: AsyncSession) -> UUID:
    user_id = new_id()
    await session.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": user_id})
    return user_id


def document() -> dict[str, Any]:
    return empty_document("Film", "16:9", 30, TRACKS).model_dump(mode="json")


async def make_project(store: SqlStudioRepository, user_id: UUID) -> StudioProject:
    project = StudioProject(
        id=new_id(),
        user_id=user_id,
        name="Film",
        aspect="16:9",
        fps=30,
        duration_ms=0,
        version=1,
        document=document(),
        history={"undo": [], "redo": []},
    )
    await store.add(project)
    await store.add(
        StudioRevision(
            id=new_id(),
            project_id=project.id,
            user_id=user_id,
            number=1,
            author="user",
            kind="create",
            target_number=None,
            summary="Created the project",
            op_count=0,
            has_snapshot=True,
            payload={"ops": [], "inverse": [], "snapshot": document()},
        )
    )
    return project


def new_export(project: StudioProject, key: str | None = None) -> StudioExport:
    return StudioExport(
        id=new_id(),
        project_id=project.id,
        user_id=project.user_id,
        project_version=project.version,
        status=ExportStatus.QUEUED.value,
        progress=0,
        resolution="1080p",
        source="web",
        duration_ms=5000,
        width=1920,
        height=1080,
        document=document(),
        credits_estimated=3,
        credits_reserved=3,
        idempotency_key=key,
    )


async def test_lookups_include_the_owner(rolled_back_session: AsyncSession) -> None:
    store = SqlStudioRepository(rolled_back_session)
    owner, stranger = await make_user(rolled_back_session), await make_user(rolled_back_session)
    project = await make_project(store, owner)
    export = new_export(project, "key-1")
    await store.add(export)

    assert await store.project(owner, project.id) is not None
    assert await store.project(stranger, project.id) is None
    assert await store.revision(stranger, project.id, 1) is None
    assert await store.export(stranger, export.id) is None
    assert await store.export_by_key(stranger, "key-1") is None
    assert (await store.export_by_key(owner, "key-1")) is not None
    assert not await store.delete_project(stranger, project.id)
    assert [row.id for row in await store.projects(owner, None, 10)] == [project.id]
    assert await store.projects(stranger, None, 10) == []


async def test_revisions_are_append_only_but_go_with_their_project(rolled_back_session: AsyncSession) -> None:
    store = SqlStudioRepository(rolled_back_session)
    owner = await make_user(rolled_back_session)
    project = await make_project(store, owner)

    async with rolled_back_session.begin_nested():
        with pytest.raises(DBAPIError, match="append-only"):
            await rolled_back_session.execute(
                text("UPDATE studio_revisions SET summary = 'x' WHERE project_id = :id"), {"id": project.id}
            )
    async with rolled_back_session.begin_nested():
        with pytest.raises(DBAPIError, match="append-only"):
            await rolled_back_session.execute(
                text("DELETE FROM studio_revisions WHERE project_id = :id"), {"id": project.id}
            )

    assert await store.delete_project(owner, project.id)
    remaining = await rolled_back_session.scalar(
        text("SELECT count(*) FROM studio_revisions WHERE project_id = :id"), {"id": project.id}
    )
    assert remaining == 0


async def test_a_revision_number_and_an_idempotency_key_are_unique(rolled_back_session: AsyncSession) -> None:
    store = SqlStudioRepository(rolled_back_session)
    owner = await make_user(rolled_back_session)
    project = await make_project(store, owner)
    await store.add(new_export(project, "same-key"))

    async with rolled_back_session.begin_nested():
        with pytest.raises(IntegrityError):
            await store.add(new_export(project, "same-key"))
    async with rolled_back_session.begin_nested():
        with pytest.raises(IntegrityError):
            await store.add(
                StudioRevision(
                    id=new_id(),
                    project_id=project.id,
                    user_id=owner,
                    number=1,
                    author="agent",
                    kind="edit",
                    target_number=None,
                    summary="",
                    op_count=1,
                    has_snapshot=False,
                    payload={"ops": [], "inverse": []},
                )
            )


async def test_an_export_moves_only_from_the_expected_status(rolled_back_session: AsyncSession) -> None:
    store = SqlStudioRepository(rolled_back_session)
    owner = await make_user(rolled_back_session)
    project = await make_project(store, owner)
    export = new_export(project)
    await store.add(export)

    moved = await store.move_export(export.id, [ExportStatus.QUEUED], ExportStatus.PREPARING, {"progress": 5})
    stale = await store.move_export(export.id, [ExportStatus.QUEUED], ExportStatus.CANCELLED, {})

    assert moved is not None
    assert moved.status == ExportStatus.PREPARING.value
    assert stale is None
    assert [row.id for row in await store.active_exports(owner, project.id)] == [export.id]


async def test_the_schema_refuses_a_charge_above_the_reservation(rolled_back_session: AsyncSession) -> None:
    store = SqlStudioRepository(rolled_back_session)
    owner = await make_user(rolled_back_session)
    project = await make_project(store, owner)
    export = new_export(project)
    export.credits_charged = 4

    async with rolled_back_session.begin_nested():
        with pytest.raises(IntegrityError, match="ck_studio_exports_charge_within_reservation"):
            await store.add(export)


async def test_assets_are_listed_and_counted_per_owner_and_project(rolled_back_session: AsyncSession) -> None:
    store = SqlStudioRepository(rolled_back_session)
    owner = await make_user(rolled_back_session)
    project = await make_project(store, owner)
    asset = StudioAsset(
        id=new_id(),
        project_id=project.id,
        user_id=owner,
        source="upload",
        kind="video",
        status="pending",
        label="clip.mp4",
        original_extension="mp4",
        original_size_bytes=10,
        has_audio=False,
        thumbnail_count=0,
        transcript_status="none",
    )
    await store.add(asset)

    assert [row.id for row in await store.assets(owner, project.id)] == [asset.id]
    assert await store.assets(await make_user(rolled_back_session), project.id) == []
    assert await store.count_assets(project.id) == 1
