import pytest
from pydantic import TypeAdapter
from tests.fakes.studio import build_studio_harness
from tests.unit.modules.studio.support import USER, add_clip_request, new_project, ready_asset, revision
from tests.unit.modules.studio.test_agent_service import Events

from motionile.core.errors import AppError
from motionile.core.ids import new_id
from motionile.engine.ai.studio import AgentTurnRequest, AgentTurnResult
from motionile.engine.studio import AssetCatalog, StudioOp
from motionile.engine.studio.prepare import prepare_edit
from motionile.modules.studio.agent_service import StudioAgentService
from motionile.modules.studio.domain import AGENT_TURN_REFERENCE, RevisionAuthor
from motionile.modules.studio.schemas import AgentTurnCreateRequest
from motionile.modules.studio.service import SCREEN_CHUNK_CHARS, screening_chunks

OPS = TypeAdapter(list[StudioOp])
TITLE_TRACK = "018f0000-0000-7000-8000-0000000000f9"


async def test_captions_expanded_from_a_transcript_are_screened_before_they_are_saved() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    asset = await ready_asset(harness, project.id, words=[[200, 600, "Forbidden"], [700, 1100, "words."]])
    added = await harness.service.apply_revision(USER, project.id, add_clip_request(project, asset.id))
    clip_id = added.project.document.tracks[0].clips[0].id
    harness.screen.blocked.add("Forbidden words.")

    with pytest.raises(AppError) as raised:
        await harness.service.apply_revision(
            USER,
            project.id,
            revision(added.project.version, {"op": "add_captions_from_transcript", "sourceClipId": clip_id}),
        )

    assert raised.value.code == "content_blocked"
    assert (await harness.service.get_project(USER, project.id)).version == added.project.version


@pytest.mark.parametrize(
    "op",
    [
        {"op": "set_project", "name": "Forbidden words"},
        {"op": "add_track", "track": {"kind": "overlay", "name": "Forbidden words"}},
    ],
)
async def test_project_and_track_names_are_screened(op: dict[str, object]) -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    harness.screen.blocked.add("Forbidden words")

    with pytest.raises(AppError) as raised:
        await harness.service.apply_revision(USER, project.id, revision(1, op))

    assert raised.value.code == "content_blocked"


async def test_a_track_rename_is_screened() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    harness.screen.blocked.add("Forbidden words")
    track_id = project.document.tracks[0].id

    with pytest.raises(AppError):
        await harness.service.apply_revision(
            USER, project.id, revision(1, {"op": "update_track", "trackId": track_id, "name": "Forbidden words"})
        )


async def test_a_project_name_is_screened_when_it_is_created() -> None:
    harness = build_studio_harness()
    harness.screen.blocked.add("Forbidden words")

    with pytest.raises(AppError):
        await new_project(harness, name="Forbidden words")

    assert harness.world.projects == {}


class ScriptedRunner:
    async def run(self, request: AgentTurnRequest, assets: AssetCatalog) -> AgentTurnResult:
        ops = OPS.validate_python(
            [
                {"op": "add_track", "track": {"id": TITLE_TRACK, "kind": "overlay", "name": "Titles"}, "index": 0},
                {
                    "op": "add_clip",
                    "trackId": TITLE_TRACK,
                    "clip": {"kind": "text", "startMs": 0, "durationMs": 1000, "text": {"content": "Forbidden words"}},
                },
            ]
        )
        edit = prepare_edit(request.document, ops, assets, {}, lambda: str(new_id()))
        return AgentTurnResult("Added a title.", "Title", edit.ops, edit.document, 1, 10)


async def test_text_the_agent_writes_is_moderated_and_a_refusal_saves_and_charges_nothing() -> None:
    harness = build_studio_harness()
    project = await new_project(harness)
    harness.screen.blocked.add("Forbidden words")
    service = StudioAgentService(harness.service, ScriptedRunner(), harness.screen)
    events = Events()

    await service.run_turn(USER, project.id, AgentTurnCreateRequest(message="add a title", base_version=1), events)

    assert events.names() == ["turn.started", "turn.failed"]
    assert events.items[-1][1]["code"] == "content_blocked"
    reservation = next(iter(harness.credits.reservations.values()))
    assert reservation.ref_type == AGENT_TURN_REFERENCE
    assert reservation.status == "released"
    assert not any(item.author == RevisionAuthor.AGENT.value for item in harness.world.revisions)
    assert (await harness.service.get_project(USER, project.id)).version == 1


def test_screening_joins_short_texts_and_splits_at_the_chunk_size() -> None:
    lines = ["a" * 600] * 5

    chunks = screening_chunks([*lines, "   ", ""])

    assert all(len(chunk) <= SCREEN_CHUNK_CHARS for chunk in chunks)
    assert "\n".join(chunks).split("\n") == lines
    assert screening_chunks(["one", "two"]) == ["one\ntwo"]
