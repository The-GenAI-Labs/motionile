import json
from collections.abc import Sequence
from typing import Any, cast
from uuid import UUID

import pytest
from mcp.shared.exceptions import MCPError
from mcp_types import CallToolResult, TextResourceContents
from tests.fakes.mcp import (
    BRAND_PROFILE_ID,
    OTHER_USER_ID,
    VIDEO_ID,
    FakeCreation,
    FakePublishing,
    FakeScreen,
    principal,
    sample_storyboard,
)
from tests.unit.mcp_server.support import connected, new_world

from motionile.core.errors import AppError
from motionile.engine.ai.formats import ProductFields, fields_text
from motionile.engine.ai.storyboard_v3 import StoryboardV3
from motionile.engine.safety import Decision, SafetyVerdict, SubjectType, TextSubject
from motionile.mcp.backend import safety as safety_backend
from motionile.mcp.backend.safety import SafetyScreen
from motionile.mcp.errors import app_error_failure
from motionile.mcp.models.creation import CreateVideoInput, RegenerateStoryboardInput, ReviseVideoInput
from motionile.mcp.models.memory import AddMemoryInput
from motionile.mcp.models.publishing import DraftPublicationInput
from motionile.mcp.models.videos import ListVideosInput
from motionile.mcp.registry import marked_texts
from motionile.mcp.resource_catalog import STORYBOARD_V3_SCHEMA_URI
from motionile.mcp.scopes import CATALOG_READ, SCOPES, SKILLS_READ, TOOL_SCOPES, VIDEOS_READ
from motionile.mcp.tools.creation import creation_texts
from motionile.modules.safety import ContentBlockedError, ContentHeldError, SafetyUnavailableError, raise_for_verdict

ACCOUNT = "0199eb00-0000-7000-8000-0000000000f1"
UPLOADED_ASSET = UUID("0199eb00-0000-7000-8000-0000000000aa")
OTHER_ASSET = UUID("0199eb00-0000-7000-8000-0000000000ab")


def structured(result: CallToolResult) -> dict[str, Any]:
    content: object = result.structured_content
    assert isinstance(content, dict)
    return cast("dict[str, Any]", content)


def create_arguments(**options: Any) -> dict[str, Any]:
    return {
        "query": "How does Redis caching work?",
        "options": {"durationSeconds": 60, **options},
        "maxCredits": 80,
        "idempotencyKey": "redis-explainer-001",
    }


def v3_storyboard(selection: dict[str, Any] | None = None) -> StoryboardV3:
    base = sample_storyboard().model_dump(mode="json", by_alias=True)
    request: dict[str, Any] = {
        "id": "hero",
        "role": "background",
        "description": "A server rack in soft light",
        "aspects": ["16:9"],
        "altText": "Server rack",
    }
    if selection is not None:
        request["selection"] = selection
    base["scenes"][0]["mediaRequests"] = [request]
    return StoryboardV3.model_validate(
        {
            **base,
            "version": 3,
            "videoType": "educational-explainer",
            "claims": [{"id": "speed", "text": "Caches answer fast", "source": "user_input", "sceneIds": ["intro"]}],
        }
    )


def test_untrusted_text_fields_are_collected_and_other_fields_are_not() -> None:
    created = CreateVideoInput.model_validate(create_arguments())
    revised = ReviseVideoInput.model_validate(
        {
            "videoId": str(VIDEO_ID),
            "instructions": "Slower please",
            "maxCredits": 10,
            "idempotencyKey": "revise-redis-01",
        }
    )
    regenerated = RegenerateStoryboardInput.model_validate({"videoId": str(VIDEO_ID), "instructions": "Fewer scenes"})
    drafted = DraftPublicationInput.model_validate(
        {"videoId": str(VIDEO_ID), "accountIds": [ACCOUNT], "tone": "formal", "instructions": "Mention the demo"}
    )
    memory = AddMemoryInput.model_validate({"content": "I teach backend engineers", "kind": "preference"})

    assert marked_texts(created) == ["How does Redis caching work?"]
    assert marked_texts(revised) == ["Slower please"]
    assert marked_texts(regenerated) == ["Fewer scenes"]
    assert marked_texts(drafted) == ["formal", "Mention the demo"]
    assert marked_texts(memory) == ["I teach backend engineers"]
    assert marked_texts(ListVideosInput.model_validate({"status": "held"})) == []


def test_create_video_also_screens_the_format_fields() -> None:
    fields = {"kind": "product", "productName": "Acme Cache", "keyFeatures": ["Fast reads"], "ctaText": "Try it"}
    created = CreateVideoInput.model_validate(create_arguments(videoType="product-demo", formatFields=fields))

    expected = fields_text(ProductFields.model_validate(fields))
    assert creation_texts(created) == ["How does Redis caching work?", expected]


async def test_create_video_screens_its_text_before_pricing_or_creating() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES)) as client:
        result = await client.call_tool("create_video", create_arguments(media="stock_only", useBrand=False))

    assert not result.is_error, result.content
    assert world.screen.screened == [["How does Redis caching work?"]]
    assert world.creation.created


@pytest.mark.parametrize(
    ("refusal", "code", "reason"),
    [
        (ContentBlockedError(code="policy_prompt_injection"), "refused", "policy_prompt_injection"),
        (ContentBlockedError(), "refused", "content_blocked"),
        (ContentHeldError(), "refused", "content_held"),
        (SafetyUnavailableError(), "unavailable", "safety_unavailable"),
    ],
)
async def test_refused_input_is_a_tool_error_and_nothing_is_priced_or_created(
    refusal: AppError, code: str, reason: str
) -> None:
    world = new_world(screen=FakeScreen(refusal=refusal))
    async with connected(world, principal(*SCOPES)) as client:
        result = await client.call_tool("create_video", create_arguments())

    assert result.is_error
    assert structured(result)["code"] == code
    assert structured(result)["reason"] == reason
    assert world.account.quotes == []
    assert world.creation.created == []
    assert world.spend.reservations == []


async def test_tools_without_untrusted_text_skip_the_screen() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES)) as client:
        await client.call_tool("list_videos", {"status": "held"})
        await client.call_tool("get_video", {"videoId": str(VIDEO_ID)})

    assert world.screen.screened == []


async def test_list_brand_profiles_returns_only_the_callers_profiles() -> None:
    async with connected(new_world(), principal(SKILLS_READ)) as client:
        mine = structured(await client.call_tool("list_brand_profiles", {}))
    async with connected(new_world(), principal(SKILLS_READ, user_id=OTHER_USER_ID)) as client:
        theirs = structured(await client.call_tool("list_brand_profiles", {}))

    assert [profile["id"] for profile in mine["profiles"]] == [str(BRAND_PROFILE_ID)]
    assert mine["profiles"][0]["isDefault"] is True
    assert mine["manageUrl"].endswith("/brand")
    assert theirs["profiles"] == []


async def test_list_formats_names_the_video_types_and_their_fields() -> None:
    async with connected(new_world(), principal(SKILLS_READ)) as client:
        result = structured(await client.call_tool("list_formats", {}))

    assert result["defaultVideoType"] == "educational-explainer"
    assert {item["slug"]: item["fieldsKind"] for item in result["formats"]} == {
        "educational-explainer": "none",
        "product-demo": "product",
    }


async def test_the_new_read_tools_need_skills_read() -> None:
    async with connected(new_world(), principal(CATALOG_READ, VIDEOS_READ)) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        with pytest.raises(MCPError, match="Unknown tool"):
            await client.call_tool("list_brand_profiles", {})

    assert TOOL_SCOPES["list_brand_profiles"] == (SKILLS_READ,)
    assert TOOL_SCOPES["list_formats"] == (SKILLS_READ,)
    assert {"list_brand_profiles", "list_formats"}.isdisjoint(names)


async def test_a_held_video_can_be_listed_by_status() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        result = await client.call_tool("list_videos", {"status": "held"})

    assert not result.is_error, result.content


async def test_get_video_reports_the_video_type_and_disclosure() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        video = structured(await client.call_tool("get_video", {"videoId": str(VIDEO_ID)}))

    assert video["videoType"] == "educational-explainer"
    assert video["aiDisclosure"] == "ai_assisted"
    assert video["hold"] is None


async def test_a_storyboard_at_version_three_round_trips_with_claims_and_media_requests() -> None:
    world = new_world(creation=FakeCreation(content=v3_storyboard()))
    async with connected(world, principal(*SCOPES)) as client:
        shown = structured(await client.call_tool("get_storyboard", {"videoId": str(VIDEO_ID)}))
        content = shown["content"]
        content["scenes"][0]["mediaRequests"][0]["selection"] = {
            "kind": "stock",
            "provider": "pexels",
            "stockId": "12345",
        }
        updated = await client.call_tool(
            "update_storyboard", {"videoId": str(VIDEO_ID), "expectedVersion": shown["version"], "content": content}
        )

    assert [scene["mediaRequests"] for scene in shown["scenes"]] == [1, 0, 0]
    assert shown["videoType"] == "educational-explainer"
    assert [claim["id"] for claim in shown["claims"]] == ["speed"]
    assert shown["content"]["scenes"][0]["mediaRequests"][0]["id"] == "hero"
    assert not updated.is_error, updated.content
    saved = world.creation.content
    assert isinstance(saved, StoryboardV3)
    assert saved.scenes[0].media_requests[0].selection.kind == "stock"


async def test_a_new_upload_selection_is_refused_over_mcp() -> None:
    world = new_world(creation=FakeCreation(content=v3_storyboard()))
    async with connected(world, principal(*SCOPES)) as client:
        shown = structured(await client.call_tool("get_storyboard", {"videoId": str(VIDEO_ID)}))
        content = shown["content"]
        content["scenes"][0]["mediaRequests"][0]["selection"] = {"kind": "upload", "assetId": str(OTHER_ASSET)}
        result = await client.call_tool(
            "update_storyboard", {"videoId": str(VIDEO_ID), "expectedVersion": shown["version"], "content": content}
        )

    assert result.is_error
    body = structured(result)
    assert body["code"] == "validation_failed"
    assert body["reason"] == "media_upload_not_supported"
    assert body["errors"][0]["field"] == "arguments.content.scenes.0.mediaRequests.0.selection"
    assert world.creation.version == 1


async def test_an_upload_chosen_in_the_web_app_survives_an_mcp_edit() -> None:
    kept = {"kind": "upload", "assetId": str(UPLOADED_ASSET)}
    world = new_world(creation=FakeCreation(content=v3_storyboard(kept)))
    async with connected(world, principal(*SCOPES)) as client:
        shown = structured(await client.call_tool("get_storyboard", {"videoId": str(VIDEO_ID)}))
        content = shown["content"]
        content["scenes"][1]["narration"] = "A cache answers repeated reads from memory."
        result = await client.call_tool(
            "update_storyboard", {"videoId": str(VIDEO_ID), "expectedVersion": shown["version"], "content": content}
        )

    assert not result.is_error, result.content
    assert world.creation.version == 2


async def test_draft_publication_reports_the_ai_label_and_refuses_to_remove_a_required_one() -> None:
    world = new_world(publishing=FakePublishing(disclosure_required=True))
    arguments: dict[str, Any] = {"videoId": str(VIDEO_ID), "accountIds": [ACCOUNT]}
    async with connected(world, principal(*SCOPES)) as client:
        drafted = structured(await client.call_tool("draft_publication", arguments))
        refused = await client.call_tool("draft_publication", {**arguments, "aiDisclosure": False})

    assert drafted["targets"][0]["disclosure"] == {
        "required": True,
        "applied": True,
        "method": "caption_line",
        "field": None,
        "locked": True,
    }
    assert refused.is_error
    assert structured(refused)["code"] == "refused"
    assert structured(refused)["reason"] == "disclosure_required"


async def test_draft_publication_passes_an_optional_label_choice() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES)) as client:
        drafted = structured(
            await client.call_tool(
                "draft_publication", {"videoId": str(VIDEO_ID), "accountIds": [ACCOUNT], "aiDisclosure": True}
            )
        )

    assert world.publishing.drafts[0].ai_disclosure is True
    assert drafted["targets"][0]["disclosure"]["applied"] is True
    assert world.screen.screened == []


def test_a_blocked_injection_keeps_its_policy_code_as_the_reason() -> None:
    verdict = SafetyVerdict(Decision.BLOCK, reason_code="prompt_injection", policy_code="policy_prompt_injection")
    with pytest.raises(AppError) as raised:
        raise_for_verdict(verdict)

    content = app_error_failure(raised.value, billing_url="https://app.motionile.test").content("request-1")

    assert (content["code"], content["reason"]) == ("refused", "policy_prompt_injection")


def test_safety_and_disclosure_codes_map_to_refusals() -> None:
    for error in (ContentBlockedError(), ContentHeldError()):
        assert app_error_failure(error, billing_url="https://app.motionile.test").code == "refused"
    assert app_error_failure(SafetyUnavailableError(), billing_url="https://app.motionile.test").code == "unavailable"


async def test_the_storyboard_v3_schema_is_a_public_resource() -> None:
    async with connected(new_world(), principal(SKILLS_READ)) as client:
        listed = [resource.uri for resource in (await client.list_resources()).resources]
        read = await client.read_resource(STORYBOARD_V3_SCHEMA_URI)

    assert STORYBOARD_V3_SCHEMA_URI in listed
    assert read.cache_scope == "public"
    content = read.contents[0]
    assert isinstance(content, TextResourceContents)
    schema = json.loads(content.text)
    assert schema["$id"] == STORYBOARD_V3_SCHEMA_URI
    assert {"videoType", "claims", "scenes"} <= set(schema["properties"])


async def test_the_storyboard_v3_schema_needs_skills_read() -> None:
    async with connected(new_world(), principal(CATALOG_READ)) as client:
        with pytest.raises(MCPError, match="Resource not found"):
            await client.read_resource(STORYBOARD_V3_SCHEMA_URI)


class RecordingSafety:
    def __init__(self, decisions: Sequence[Decision]) -> None:
        self._decisions = decisions
        self.subjects: list[TextSubject] = []

    async def check_texts(self, subjects: Sequence[TextSubject]) -> list[SafetyVerdict]:
        self.subjects.extend(subjects)
        return [
            SafetyVerdict(
                decision=decision,
                reason_code=None if decision is Decision.ALLOW else "moderation_hate",
                policy_code=None,
            )
            for decision in self._decisions
        ]


@pytest.mark.parametrize(
    ("decisions", "expected"),
    [
        ((Decision.ALLOW, Decision.ALLOW), None),
        ((Decision.REVIEW, Decision.BLOCK), "content_blocked"),
        ((Decision.ALLOW, Decision.REVIEW), "content_held"),
    ],
)
async def test_the_safety_screen_checks_every_text_as_mcp_input(
    monkeypatch: pytest.MonkeyPatch, decisions: tuple[Decision, ...], expected: str | None
) -> None:
    recording = RecordingSafety(decisions)

    def service_for(session: object, resources: object) -> RecordingSafety:
        del session, resources
        return recording

    monkeypatch.setattr(safety_backend, "safety_service_for", service_for)
    screen = SafetyScreen(cast("Any", object()))
    caller = principal(*SCOPES)
    if expected is None:
        await screen.screen(caller, ["first", "  ", "second"])
    else:
        with pytest.raises(AppError) as raised:
            await screen.screen(caller, ["first", "second"])
        assert raised.value.code == expected

    assert [subject.text for subject in recording.subjects] == ["first", "second"]
    assert {subject.subject_type for subject in recording.subjects} == {SubjectType.MCP_INPUT}
    assert all(subject.untrusted and subject.user_id == caller.user_id for subject in recording.subjects)
