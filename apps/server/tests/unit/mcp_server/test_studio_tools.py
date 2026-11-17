from typing import Any, cast

import pytest
from mcp.shared.exceptions import MCPError
from mcp_types import CallToolResult
from tests.fakes.mcp import STUDIO_EXPORT_CREDITS, STUDIO_PROJECT, FakeSpend, principal
from tests.unit.mcp_server.support import connected, new_world

from motionile.mcp.scopes import SCOPES, STUDIO_READ, STUDIO_WRITE, TOOL_SCOPES
from motionile.mcp.tools import core_registry

STUDIO_TOOLS = ("list_studio_projects", "get_studio_project", "edit_studio_project", "export_studio_project")


def structured(result: CallToolResult) -> dict[str, Any]:
    content: object = result.structured_content
    assert isinstance(content, dict)
    return cast("dict[str, Any]", content)


def export_args(max_credits: int = 50, key: str = "export-key-0001") -> dict[str, Any]:
    return {"projectId": str(STUDIO_PROJECT), "maxCredits": max_credits, "idempotencyKey": key}


def test_the_studio_tools_need_the_studio_scopes_and_declare_their_hints() -> None:
    tools = {tool.name: tool for tool in core_registry().tools}

    assert TOOL_SCOPES["list_studio_projects"] == (STUDIO_READ,)
    assert TOOL_SCOPES["get_studio_project"] == (STUDIO_READ,)
    assert TOOL_SCOPES["edit_studio_project"] == (STUDIO_WRITE,)
    assert TOOL_SCOPES["export_studio_project"] == (STUDIO_WRITE,)
    assert tools["list_studio_projects"].read_only
    assert tools["get_studio_project"].read_only
    assert not tools["edit_studio_project"].read_only
    assert tools["edit_studio_project"].destructive
    assert tools["export_studio_project"].idempotent
    assert "mcp.submit" in tools["export_studio_project"].rate_policies
    assert all("Example:" in tools[name].description for name in STUDIO_TOOLS)


async def test_a_read_only_connection_cannot_see_the_studio_tools() -> None:
    world = new_world()
    async with connected(world, principal("videos:read")) as client:
        listed = await client.list_tools()

    assert not {tool.name for tool in listed.tools} & set(STUDIO_TOOLS)


async def test_projects_are_listed_and_read() -> None:
    world = new_world()
    async with connected(world, principal(STUDIO_READ)) as client:
        listing = await client.call_tool("list_studio_projects", {"limit": 5})
        detail = await client.call_tool("get_studio_project", {"projectId": str(STUDIO_PROJECT)})

    assert structured(listing)["projects"][0]["id"] == str(STUDIO_PROJECT)
    body = structured(detail)
    assert body["version"] == 3
    assert body["document"]["schema"] == "studio-timeline@1"


async def test_edits_need_the_write_scope() -> None:
    world = new_world()
    async with connected(world, principal(STUDIO_READ)) as client:
        with pytest.raises(MCPError, match="Unknown tool"):
            await client.call_tool(
                "edit_studio_project",
                {"projectId": str(STUDIO_PROJECT), "baseVersion": 3, "ops": [{"op": "set_project", "aspect": "9:16"}]},
            )

    assert world.studio.edits == []


async def test_an_edit_is_passed_through_with_its_base_version() -> None:
    world = new_world()
    async with connected(world, principal(STUDIO_READ, STUDIO_WRITE)) as client:
        result = await client.call_tool(
            "edit_studio_project",
            {
                "projectId": str(STUDIO_PROJECT),
                "baseVersion": 3,
                "ops": [{"op": "set_project", "aspect": "9:16"}],
                "summary": "Vertical",
            },
        )

    assert structured(result)["version"] == 4
    assert world.studio.edits[0].base_version == 3


async def test_an_invalid_operation_is_a_validation_failure() -> None:
    world = new_world()
    async with connected(world, principal(STUDIO_WRITE)) as client:
        result = await client.call_tool(
            "edit_studio_project",
            {"projectId": str(STUDIO_PROJECT), "baseVersion": 3, "ops": [{"op": "launch_rockets"}]},
        )

    assert structured(result)["code"] == "validation_failed"
    assert world.studio.edits == []


async def test_an_export_reserves_against_the_daily_limit() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES)) as client:
        result = await client.call_tool("export_studio_project", export_args())

    assert structured(result)["status"] == "queued"
    assert world.spend.reservations[0][1:] == ("studio_export", world.spend.reservations[0][2], STUDIO_EXPORT_CREDITS)
    assert world.studio.reserved_by_hook == [STUDIO_EXPORT_CREDITS]


async def test_an_export_above_max_credits_reserves_nothing() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES)) as client:
        result = await client.call_tool("export_studio_project", export_args(max_credits=STUDIO_EXPORT_CREDITS - 1))

    body = structured(result)
    assert body["code"] == "limit_exceeded"
    assert body["reason"] == "max_credits_exceeded"
    assert world.studio.exported == []


async def test_the_daily_limit_refuses_an_export() -> None:
    world = new_world(spend=FakeSpend(remaining_credits=1))
    async with connected(world, principal(*SCOPES)) as client:
        result = await client.call_tool("export_studio_project", export_args())

    assert structured(result)["code"] == "limit_exceeded"
    assert world.studio.exported == []


async def test_a_repeated_export_key_returns_the_first_result() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES)) as client:
        first = await client.call_tool("export_studio_project", export_args())
        second = await client.call_tool("export_studio_project", export_args())

    assert structured(first) == structured(second)
    assert len(world.studio.exported) == 1


async def test_track_and_project_names_in_an_edit_are_screened_as_untrusted_text() -> None:
    world = new_world()
    async with connected(world, principal(STUDIO_WRITE)) as client:
        await client.call_tool(
            "edit_studio_project",
            {
                "projectId": str(STUDIO_PROJECT),
                "baseVersion": 3,
                "ops": [
                    {"op": "add_track", "track": {"kind": "overlay", "name": "mo-fake-injection:malicious"}},
                    {"op": "set_project", "name": "Renamed film"},
                ],
            },
        )

    assert world.screen.screened == [["mo-fake-injection:malicious", "Renamed film"]]
