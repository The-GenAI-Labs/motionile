import re

import pytest
from mcp.shared.exceptions import MCPError
from mcp_types import TextResourceContents
from tests.fakes.mcp import MEDIA_ORIGIN, OTHER_USER_ID, PUBLICATION_ID, VIDEO_ID, principal
from tests.unit.mcp_server.support import LEGACY, MODERN, connected, new_world

from motionile.mcp.prompts import PROMPTS
from motionile.mcp.resource_catalog import CONTRACT_URI, STORYBOARD_SCHEMA_URI, UNPUBLISHED_SUMMARY
from motionile.mcp.scopes import CATALOG_READ, SCOPES
from motionile.mcp.tools import core_registry
from motionile.mcp.ui.resources import (
    APP_MIME_TYPE,
    STORYBOARD_REVIEW_URI,
    UI_RESOURCES,
    VIDEO_CARD_URI,
    UiResource,
    ui_document,
)

EXTERNAL_TAG = re.compile(r"<(script|link|iframe|img|object|embed)\b[^>]*\b(src|href)\s*=", re.IGNORECASE)
URL = re.compile(r"https?://[^\s\"'`)]+")


@pytest.mark.parametrize("mode", [MODERN, LEGACY])
async def test_resources_follow_the_grant(mode: str) -> None:
    async with connected(new_world(), principal(CATALOG_READ), mode=mode) as client:
        listed = await client.list_resources()
        templates = await client.list_resource_templates()

    uris = {str(resource.uri) for resource in listed.resources}
    assert CONTRACT_URI not in uris
    assert {item.uri for item in UI_RESOURCES} <= uris
    assert [template.uri_template for template in templates.resource_templates] == [
        "motionile://topics/{category}/{subcategory}/{topic}"
    ]


async def test_the_contract_and_schemas_are_public_and_cacheable() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        contract = await client.read_resource(CONTRACT_URI)
        schema = await client.read_resource(STORYBOARD_SCHEMA_URI)

    assert contract.cache_scope == "public"
    assert isinstance(schema.contents[0], TextResourceContents)
    assert "motionile://schemas/storyboard@2" in schema.contents[0].text


async def test_videos_and_publications_are_owner_only_resources() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        video = await client.read_resource(f"motionile://videos/{VIDEO_ID}")
        publication = await client.read_resource(f"motionile://publications/{PUBLICATION_ID}")
    assert video.cache_scope == "private"
    assert publication.contents

    async with connected(new_world(), principal(*SCOPES, user_id=OTHER_USER_ID)) as client:
        with pytest.raises(MCPError, match="Resource not found"):
            await client.read_resource(f"motionile://videos/{VIDEO_ID}")


async def test_a_built_in_skill_without_a_reviewed_summary_reads_as_its_metadata_only() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        summarised = await client.read_resource("motionile://skills/minimal-dark")
        unpublished = await client.read_resource("motionile://skills/kinetic-typography")

    assert isinstance(summarised.contents[0], TextResourceContents)
    assert isinstance(unpublished.contents[0], TextResourceContents)
    assert UNPUBLISHED_SUMMARY not in summarised.contents[0].text
    assert unpublished.contents[0].text == f"# Kinetic typography\n\nMoving words\n\n{UNPUBLISHED_SUMMARY}\n"


async def test_a_resource_needs_its_scope() -> None:
    async with connected(new_world(), principal(CATALOG_READ)) as client:
        with pytest.raises(MCPError, match="Resource not found"):
            await client.read_resource(f"motionile://videos/{VIDEO_ID}")


async def test_ui_resources_declare_only_the_media_origin() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        listed = await client.list_resources()
        read = await client.read_resource(UI_RESOURCES[0].uri)

    ui = [resource for resource in listed.resources if str(resource.uri).startswith("ui://")]
    assert ui
    for resource in ui:
        assert resource.mime_type == APP_MIME_TYPE
        assert resource.meta is not None
        assert resource.meta["ui"]["csp"] == {"resourceDomains": [MEDIA_ORIGIN]}
    content = read.contents[0]
    assert content.mime_type == APP_MIME_TYPE
    assert content.meta is not None
    assert content.meta["ui"]["csp"] == {"resourceDomains": [MEDIA_ORIGIN]}


@pytest.mark.parametrize("resource", UI_RESOURCES, ids=lambda item: item.name)
def test_ui_documents_are_self_contained(resource: UiResource) -> None:
    document = ui_document(resource.uri)

    assert document.startswith("<!doctype html>")
    assert EXTERNAL_TAG.search(document) is None
    assert URL.findall(document) == []
    assert "ui/initialize" in document
    assert "ui/notifications/size-changed" in document
    assert "ui/notifications/tool-result" in document
    assert "--bg: #0e0e10" in document
    assert "innerHTML" not in document
    assert "<!--" not in document


def test_the_video_card_plays_only_https_urls() -> None:
    document = ui_document(UI_RESOURCES[0].uri)

    assert 'value.startsWith("https://")' in document
    assert "<video" in document


def test_the_video_card_shows_the_hold_media_resolution_and_claim_sources() -> None:
    document = ui_document(VIDEO_CARD_URI)

    for field_name in ("video.hold", "video.media", "failureCode", "video.claimDetails", "sourceRef"):
        assert field_name in document
    assert 'aria-labelledby="media-heading"' in document
    assert 'aria-labelledby="claims-heading"' in document


def test_the_storyboard_review_lists_media_requests_and_claims() -> None:
    document = ui_document(STORYBOARD_REVIEW_URI)

    for field_name in ("scene.mediaRequests", "media.selection", "data.claims", "sourceRef"):
        assert field_name in document


def test_ui_actions_call_tools_that_exist_or_are_announced() -> None:
    known = {spec.name for spec in core_registry().tools} | {"update_storyboard", "approve_storyboard"}
    for resource in UI_RESOURCES:
        called = set(re.findall(r'callTool\("([a-z_]+)"', ui_document(resource.uri)))
        called |= set(re.findall(r'run\("([a-z_]+)"', ui_document(resource.uri)))
        assert called <= known, resource.uri


async def test_every_prompt_names_only_real_or_announced_tools() -> None:
    known = {spec.name for spec in core_registry().tools} | {
        "create_video",
        "get_storyboard",
        "update_storyboard",
        "regenerate_storyboard",
        "approve_storyboard",
        "validate_storyboard",
        "validate_scenes",
        "render_custom_video",
    }
    async with connected(new_world(), principal(*SCOPES)) as client:
        listed = await client.list_prompts()
        assert [prompt.name for prompt in listed.prompts] == [prompt.name for prompt in PROMPTS]
        for prompt in PROMPTS:
            arguments = {argument.name: "redis" for argument in prompt.arguments}
            result = await client.get_prompt(prompt.name, arguments)
            text = result.model_dump_json()
            named = set(re.findall(r"\b([a-z]+(?:_[a-z]+)+)\b", text))
            tools = {name for name in named if name in known or name.startswith(("get_", "list_", "add_"))}
            assert tools <= known, prompt.name
            assert tools


async def test_a_prompt_requires_its_required_arguments() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        with pytest.raises(MCPError, match="Missing prompt arguments"):
            await client.get_prompt("quick-video", {})
