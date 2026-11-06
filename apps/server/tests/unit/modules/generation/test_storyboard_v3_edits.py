import copy
from typing import Any

import pytest
from tests.unit.modules.generation.support import Harness, storyboard_content

from motionile.core.ids import new_id
from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.ai.storyboard_v3 import StoryboardV3
from motionile.modules.generation import StoryboardInvalidError
from motionile.modules.generation.models import Job
from motionile.modules.generation.schemas import StoryboardUpdateRequest


def v3_content(**overrides: Any) -> dict[str, Any]:
    content = copy.deepcopy(storyboard_content())
    content["version"] = 3
    content["videoType"] = "educational-explainer"
    content["claims"] = []
    content["scenes"][0]["mediaRequests"] = [
        {
            "id": "hero",
            "role": "background",
            "description": "Soft network lines glowing on a dark field",
            "aspects": ["16:9"],
            "altText": "Glowing network lines",
        }
    ]
    content.update(overrides)
    return content


def waiting_v3(harness: Harness, content: dict[str, Any] | None = None) -> Job:
    job = harness.world.add_job(harness.user_id, status="awaiting_approval")
    harness.world.add_storyboard(job, content or v3_content())
    return job


def update(content: dict[str, Any]) -> StoryboardUpdateRequest:
    return StoryboardUpdateRequest(expected_version=1, content=StoryboardV3.model_validate(content))


def with_selection(selection: dict[str, Any]) -> dict[str, Any]:
    content = v3_content()
    content["scenes"][0]["mediaRequests"][0]["selection"] = selection
    return content


async def test_the_view_of_a_v3_storyboard_keeps_its_media_requests(harness: Harness) -> None:
    job = waiting_v3(harness)

    view = await harness.service.storyboard(harness.session, harness.user_id, job.id)

    assert isinstance(view.content, StoryboardV3)
    assert view.content.scenes[0].media_requests[0].id == "hero"
    assert view.issues == []


async def test_a_v3_edit_with_a_stock_selection_is_saved_as_a_new_version(harness: Harness) -> None:
    job = waiting_v3(harness)

    view = await harness.service.update_storyboard(
        harness.transaction,
        harness.user_id,
        job.id,
        update(with_selection({"kind": "stock", "provider": "pexels", "stockId": "12345"})),
    )

    assert view.version == 2
    assert isinstance(view.content, StoryboardV3)
    selection = view.content.scenes[0].media_requests[0].selection
    assert (selection.kind, selection.provider, selection.stock_id) == ("stock", "pexels", "12345")


async def test_an_upload_selection_must_name_the_users_ready_scene_image(harness: Harness) -> None:
    job = waiting_v3(harness)
    mine, theirs = new_id(), new_id()
    harness.uploads.owned[mine] = harness.user_id
    harness.uploads.owned[theirs] = harness.other_id

    saved = await harness.service.update_storyboard(
        harness.transaction, harness.user_id, job.id, update(with_selection({"kind": "upload", "assetId": str(mine)}))
    )
    assert saved.version == 2

    other = waiting_v3(harness)
    with pytest.raises(StoryboardInvalidError) as raised:
        await harness.service.update_storyboard(
            harness.transaction,
            harness.user_id,
            other.id,
            update(with_selection({"kind": "upload", "assetId": str(theirs)})),
        )
    assert [error.type for error in raised.value.errors] == ["upload_not_found"]


async def test_a_claim_citing_an_unknown_source_is_refused(harness: Harness) -> None:
    job = waiting_v3(harness)
    content = v3_content(
        claims=[
            {
                "id": "speed",
                "text": "TCP retries lost packets",
                "source": "knowledge_chunk",
                "sourceRef": str(new_id()),
                "sceneIds": ["scene-0"],
            }
        ]
    )

    with pytest.raises(StoryboardInvalidError) as raised:
        await harness.service.update_storyboard(harness.transaction, harness.user_id, job.id, update(content))

    assert "claim_source_unknown" in [error.type for error in raised.value.errors]


async def test_a_user_claim_from_the_edit_itself_is_accepted(harness: Harness) -> None:
    job = waiting_v3(harness)
    content = v3_content(
        claims=[{"id": "fact", "text": "TCP has 3 handshake steps", "source": "user_input", "sceneIds": ["scene-1"]}]
    )
    content["scenes"][1]["onScreenText"] = ["3 handshake steps"]

    view = await harness.service.update_storyboard(harness.transaction, harness.user_id, job.id, update(content))

    assert view.version == 2


async def test_media_requests_beyond_the_platform_cap_are_refused(harness: Harness) -> None:
    harness.reader.values["media.max_requests_per_job"] = 0
    job = waiting_v3(harness)
    content = v3_content()
    content["summary"] = "A shorter tour of TCP."

    with pytest.raises(StoryboardInvalidError) as raised:
        await harness.service.update_storyboard(harness.transaction, harness.user_id, job.id, update(content))

    assert "media_requests_limit" in [error.type for error in raised.value.errors]


async def test_an_edit_cannot_change_the_storyboard_version(harness: Harness) -> None:
    job = waiting_v3(harness)

    with pytest.raises(StoryboardInvalidError) as raised:
        await harness.service.update_storyboard(
            harness.transaction,
            harness.user_id,
            job.id,
            StoryboardUpdateRequest(expected_version=1, content=Storyboard.model_validate(storyboard_content())),
        )

    assert [error.type for error in raised.value.errors] == ["storyboard_version"]


async def test_new_media_text_goes_through_the_guards(harness: Harness) -> None:
    job = waiting_v3(harness)
    content = v3_content()
    content["scenes"][0]["mediaRequests"][0]["description"] = "A calm harbour of data at night"

    await harness.service.update_storyboard(harness.transaction, harness.user_id, job.id, update(content))

    assert harness.guard.edits[-1] == ["A calm harbour of data at night"]
    assert harness.safety.subjects[-1].text == "A calm harbour of data at night"


async def test_the_detail_view_lists_the_storyboard_claims(harness: Harness) -> None:
    job = waiting_v3(
        harness,
        v3_content(claims=[{"id": "fact", "text": "TCP is reliable", "source": "user_input", "sceneIds": ["scene-0"]}]),
    )

    view = await harness.service.get(harness.session, harness.user_id, job.id)

    assert [claim.id for claim in view.claims] == ["fact"]
    assert view.media_summary is not None
    assert view.media_summary.requested == 0
