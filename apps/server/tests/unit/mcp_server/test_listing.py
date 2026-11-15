import re

import pytest
from mcp.shared.exceptions import MCPError
from structlog.testing import capture_logs
from tests.fakes.mcp import principal
from tests.unit.mcp_server.support import LEGACY, MODERN, connected, new_world

from motionile.mcp.scopes import CATALOG_READ, SCOPES, TOOL_SCOPES, VIDEOS_READ
from motionile.mcp.tools import core_registry
from motionile.mcp.ui.resources import OPENAI_TEMPLATE_KEY, PUBLISH_PREVIEW_URI, VIDEO_CARD_URI

NAME_PATTERN = re.compile(r"^[a-z]+(_[a-z]+)*$")
MAX_NAME_CHARS = 64
CORE_TOOLS = [spec.name for spec in core_registry().tools]


@pytest.mark.parametrize("mode", [MODERN, LEGACY])
async def test_a_full_grant_lists_every_core_tool_in_a_stable_order(mode: str) -> None:
    async with connected(new_world(), principal(*SCOPES), mode=mode) as client:
        listed = await client.list_tools()

    assert [tool.name for tool in listed.tools] == CORE_TOOLS


@pytest.mark.parametrize("mode", [MODERN, LEGACY])
async def test_the_listing_only_contains_tools_the_grant_allows(mode: str) -> None:
    async with connected(new_world(), principal(CATALOG_READ, VIDEOS_READ), mode=mode) as client:
        listed = await client.list_tools()

    names = {tool.name for tool in listed.tools}
    assert names == {name for name in CORE_TOOLS if set(TOOL_SCOPES[name]) <= {CATALOG_READ, VIDEOS_READ}}
    assert "delete_video" not in names
    assert "publish" not in names


async def test_a_hidden_tool_cannot_be_called() -> None:
    with capture_logs() as logs:
        async with connected(new_world(), principal(CATALOG_READ)) as client:
            with pytest.raises(MCPError, match="Unknown tool"):
                await client.call_tool("delete_video", {"videoId": "0199eb00-0000-7000-8000-0000000000c1"})

    [denial] = [entry for entry in logs if entry["event"] == "authz.denied"]
    assert denial["reason"] == "insufficient_scope"
    assert denial["route"] == "mcp tools/call delete_video"
    assert denial["missing_scopes"] == ["videos:manage"]


async def test_the_modern_listing_is_cached_privately() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        listed = await client.list_tools()

    assert listed.cache_scope == "private"


def test_every_tool_has_a_complete_definition() -> None:
    for spec in core_registry().tools:
        tool = spec.definition()
        assert NAME_PATTERN.fullmatch(tool.name), tool.name
        assert len(tool.name) <= MAX_NAME_CHARS
        assert tool.title
        assert tool.description is not None
        assert "Example" in tool.description
        assert "Free" in tool.description or "credits" in tool.description
        annotations = tool.annotations
        assert annotations is not None
        flags = (
            annotations.read_only_hint,
            annotations.destructive_hint,
            annotations.idempotent_hint,
            annotations.open_world_hint,
        )
        assert all(isinstance(flag, bool) for flag in flags), tool.name
        assert annotations.title == tool.title
        assert tool.input_schema["type"] == "object"
        assert tool.input_schema["additionalProperties"] is False
        assert tool.output_schema is not None
        assert tool.output_schema["type"] == "object"


def test_read_tools_are_read_only_and_writes_are_audited_writes() -> None:
    by_name = {spec.name: spec for spec in core_registry().tools}

    for name in ("list_categories", "get_video", "get_credits", "estimate", "get_publication"):
        assert by_name[name].read_only
    for name in ("delete_video", "cancel_video", "revoke_share_link"):
        assert by_name[name].destructive
        assert not by_name[name].read_only
    assert {name for name, spec in by_name.items() if spec.confirmable} == {"delete_video", "add_memory", "publish"}
    assert "mcp.submit" in by_name["publish"].rate_policies


def test_tools_with_inline_ui_link_it_for_both_hosts() -> None:
    by_name = {spec.name: spec.definition() for spec in core_registry().tools}

    for name, uri in (("get_video", VIDEO_CARD_URI), ("draft_publication", PUBLISH_PREVIEW_URI)):
        meta = by_name[name].meta
        assert meta is not None
        assert meta["ui"] == {"resourceUri": uri}
        assert meta[OPENAI_TEMPLATE_KEY] == uri


def test_the_scope_table_names_the_creation_tools_for_step_up() -> None:
    for name in (
        "create_video",
        "render_custom_video",
        "revise_video",
        "validate_storyboard",
        "validate_scenes",
        "get_storyboard",
        "update_storyboard",
        "regenerate_storyboard",
        "approve_storyboard",
    ):
        assert name in TOOL_SCOPES
