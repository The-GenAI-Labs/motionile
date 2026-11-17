import pytest
from tests.fakes.studio import build_studio_harness
from tests.unit.modules.studio.support import OTHER, USER, add_clip_request, new_project, ready_asset, revision

from motionile.core.errors import AppError
from motionile.modules.studio.exceptions import (
    StudioNothingToRedoError,
    StudioNothingToUndoError,
    StudioProjectLimitError,
    StudioProjectNotFoundError,
    StudioRestoreUnavailableError,
    StudioVersionConflictError,
)


async def test_a_new_project_starts_at_version_one_with_a_create_revision() -> None:
    harness = build_studio_harness()

    project = await new_project(harness)

    assert project.version == 1
    assert [track.kind for track in project.document.tracks] == ["video", "audio"]
    assert not project.can_undo
    revisions = await harness.service.list_revisions(USER, project.id, None, 10)
    assert [(item.number, item.kind.value) for item in revisions.items] == [(1, "create")]


async def test_the_project_limit_is_enforced() -> None:
    harness = build_studio_harness()
    for index in range(harness.settings.limits_value.max_projects_per_user):
        await new_project(harness, name=f"Project {index}")

    with pytest.raises(StudioProjectLimitError):
        await new_project(harness)


async def test_another_user_gets_not_found() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)

    with pytest.raises(StudioProjectNotFoundError):
        await harness.service.get_project(OTHER, project.id)
    with pytest.raises(StudioProjectNotFoundError):
        await harness.service.apply_revision(OTHER, project.id, revision(1, {"op": "set_project", "name": "Mine"}))
    with pytest.raises(StudioProjectNotFoundError):
        await harness.service.delete_project(OTHER, project.id)


async def test_a_revision_applies_ops_with_server_ids_and_bumps_the_version() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id)

    result = await harness.service.apply_revision(USER, project.id, add_clip_request(project, asset.id))

    assert result.revision.number == 2
    assert result.project.version == 2
    clip = result.project.document.tracks[0].clips[0]
    assert clip.asset_id == str(asset.id)
    assert result.ops[0].model_dump(mode="json")["clip"]["id"] == clip.id
    assert result.project.can_undo
    assert result.project.assets[0].proxy_url is not None


async def test_a_stale_base_version_is_a_conflict() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    await harness.service.apply_revision(USER, project.id, revision(1, {"op": "set_project", "name": "First"}))

    with pytest.raises(StudioVersionConflictError) as raised:
        await harness.service.apply_revision(USER, project.id, revision(1, {"op": "set_project", "name": "Second"}))

    assert raised.value.code == "studio_version_conflict"
    assert raised.value.extensions["currentVersion"] == 2


async def test_an_invalid_op_is_refused_with_its_code_and_nothing_is_saved() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id)
    track = project.document.tracks[0].id
    clip = {"assetId": str(asset.id), "kind": "video", "startMs": 0, "durationMs": 3000}

    with pytest.raises(AppError) as raised:
        await harness.service.apply_revision(
            USER,
            project.id,
            revision(
                1,
                {"op": "add_clip", "trackId": track, "clip": clip},
                {"op": "add_clip", "trackId": track, "clip": clip},
            ),
        )

    assert raised.value.code == "studio_clip_overlap"
    assert raised.value.extensions["opIndex"] == 1
    assert (await harness.service.get_project(USER, project.id)).version == 1
    assert len(harness.world.revisions) == 1


async def test_text_entering_the_timeline_is_screened() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    harness.screen.blocked.add("Forbidden words")
    op = {
        "op": "add_clip",
        "trackId": project.document.tracks[0].id,
        "clip": {"kind": "text", "startMs": 0, "durationMs": 1000, "text": {"content": "Forbidden words"}},
    }

    with pytest.raises(AppError) as raised:
        await harness.service.apply_revision(USER, project.id, revision(1, op))

    assert raised.value.code == "content_blocked"
    assert harness.screen.seen == ["Launch film", "Forbidden words"]


async def test_undo_and_redo_walk_the_history_as_new_revisions() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id)
    added = await harness.service.apply_revision(USER, project.id, add_clip_request(project, asset.id))

    undone = await harness.service.undo(USER, project.id, added.project.version)

    assert undone.revision.kind.value == "undo"
    assert undone.revision.target_number == 2
    assert undone.project.document.tracks[0].clips == []
    assert undone.project.can_redo
    redone = await harness.service.redo(USER, project.id, undone.project.version)
    assert redone.project.document.tracks[0].clips == added.project.document.tracks[0].clips
    assert redone.project.version == 4
    with pytest.raises(StudioNothingToRedoError):
        await harness.service.redo(USER, project.id, redone.project.version)


async def test_undo_with_nothing_to_undo_is_refused() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)

    with pytest.raises(StudioNothingToUndoError):
        await harness.service.undo(USER, project.id, 1)


async def test_a_new_edit_clears_the_redo_stack() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    renamed = await harness.service.apply_revision(USER, project.id, revision(1, {"op": "set_project", "name": "A"}))
    undone = await harness.service.undo(USER, project.id, renamed.project.version)

    edited = await harness.service.apply_revision(
        USER, project.id, revision(undone.project.version, {"op": "set_project", "name": "B"})
    )

    assert not edited.project.can_redo
    assert edited.project.can_undo


async def test_restore_brings_back_an_earlier_timeline_as_a_new_revision() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id)
    added = await harness.service.apply_revision(USER, project.id, add_clip_request(project, asset.id))
    version = added.project.version
    for name in ("Two", "Three", "Four"):
        version = (
            await harness.service.apply_revision(
                USER, project.id, revision(version, {"op": "set_project", "name": name})
            )
        ).project.version

    restored = await harness.service.restore(USER, project.id, 2, version)

    assert restored.revision.kind.value == "restore"
    assert restored.project.name == "Launch film"
    assert restored.project.document.tracks[0].clips == added.project.document.tracks[0].clips
    undone = await harness.service.undo(USER, project.id, restored.project.version)
    assert undone.project.name == "Four"


async def test_restore_is_refused_when_its_media_was_deleted() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id)
    added = await harness.service.apply_revision(USER, project.id, add_clip_request(project, asset.id))
    cleared = await harness.service.apply_revision(
        USER,
        project.id,
        revision(
            added.project.version, {"op": "delete_clips", "clipIds": [added.project.document.tracks[0].clips[0].id]}
        ),
    )
    del harness.world.assets[asset.id]

    with pytest.raises(StudioRestoreUnavailableError):
        await harness.service.restore(USER, project.id, 2, cleared.project.version)


async def test_captions_are_built_from_the_stored_transcript() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id, words=[[200, 600, "Hello"], [700, 1100, "world."]])
    added = await harness.service.apply_revision(USER, project.id, add_clip_request(project, asset.id))
    clip_id = added.project.document.tracks[0].clips[0].id

    result = await harness.service.apply_revision(
        USER,
        project.id,
        revision(added.project.version, {"op": "add_captions_from_transcript", "sourceClipId": clip_id}),
    )

    captions = result.project.document.tracks[0]
    assert captions.kind == "caption"
    assert [clip.text.content for clip in captions.clips if clip.text is not None] == ["Hello world."]


async def test_captions_without_a_transcript_answer_studio_transcript_unavailable() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id)
    added = await harness.service.apply_revision(USER, project.id, add_clip_request(project, asset.id))
    clip_id = added.project.document.tracks[0].clips[0].id

    with pytest.raises(AppError) as raised:
        await harness.service.apply_revision(
            USER,
            project.id,
            revision(added.project.version, {"op": "add_captions_from_transcript", "sourceClipId": clip_id}),
        )

    assert raised.value.code == "studio_transcript_unavailable"
    assert raised.value.status_code == 409


async def test_deleting_a_project_removes_its_objects_after_commit() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    await ready_asset(harness, project.id, words=[[0, 100, "hi"]])
    assert harness.storage.objects

    await harness.service.delete_project(USER, project.id)

    assert harness.storage.objects == {}
    with pytest.raises(StudioProjectNotFoundError):
        await harness.service.get_project(USER, project.id)


async def test_projects_are_listed_newest_first_with_a_cursor() -> None:
    harness = build_studio_harness()
    first = await new_project(harness, name="One")
    second = await new_project(harness, name="Two")

    page = await harness.service.list_projects(USER, None, 1)

    assert [item.id for item in page.items] == [second.id]
    assert page.next_cursor is not None
    rest = await harness.service.list_projects(USER, page.next_cursor, 1)
    assert [item.id for item in rest.items] == [first.id]
