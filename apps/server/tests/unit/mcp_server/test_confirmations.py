from typing import Any, cast

import pytest
from mcp.shared.exceptions import MCPError
from mcp_types import CallToolResult, ElicitResult, InputRequiredResult
from tests.fakes.mcp import VIDEO_ID, WEB_ORIGIN, principal
from tests.unit.mcp_server.support import (
    LEGACY,
    MODERN,
    Answer,
    accept,
    cancel,
    connected,
    decline,
    new_world,
    unticked,
)

from motionile.mcp.confirmations import LINK_TTL, PendingActions
from motionile.mcp.context import ClientProfile
from motionile.mcp.scopes import SCOPES
from motionile.mcp.tools import core_registry

DELETE = {"videoId": str(VIDEO_ID)}


def structured(result: CallToolResult) -> dict[str, Any]:
    content: object = result.structured_content
    assert isinstance(content, dict)
    return cast("dict[str, Any]", content)


async def test_an_accepted_elicitation_deletes_the_video() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), answer=accept) as client:
        result = await client.call_tool("delete_video", DELETE)

    assert structured(result) == {"videoId": str(VIDEO_ID), "deleted": True, "outcome": "done"}
    assert world.videos.deleted == [VIDEO_ID]
    assert [action for action, _, _ in world.audit.entries] == ["mcp.delete_video"]


@pytest.mark.parametrize(("answer", "outcome"), [(decline, "declined"), (cancel, "cancelled"), (unticked, "declined")])
async def test_a_declined_or_cancelled_elicitation_changes_nothing(answer: Answer, outcome: str) -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), answer=answer) as client:
        result = await client.call_tool("delete_video", DELETE)

    assert not result.is_error
    assert structured(result)["outcome"] == outcome
    assert world.videos.deleted == []


async def test_the_elicitation_says_exactly_what_will_happen() -> None:
    seen: list[str] = []

    def remember(params: Any) -> ElicitResult:
        seen.append(params.message)
        return ElicitResult(action="decline")

    async with connected(new_world(), principal(*SCOPES), answer=remember) as client:
        await client.call_tool("delete_video", DELETE)

    assert "Redis caching" in seen[0]
    assert "cannot be undone" in seen[0]


@pytest.mark.parametrize("mode", [MODERN, LEGACY])
async def test_without_elicitation_nothing_happens_and_a_link_is_returned(mode: str) -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), mode=mode) as client:
        result = await client.call_tool("delete_video", DELETE)

    body = structured(result)
    assert result.is_error
    assert body["code"] == "confirmation_required"
    assert str(body["confirmationUrl"]).startswith(f"{WEB_ORIGIN}/confirm/mcp/")
    assert body["expiresInSeconds"] == int(LINK_TTL.total_seconds())
    assert world.videos.deleted == []


async def test_the_confirmation_link_runs_the_action_once_for_its_owner() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), mode=LEGACY) as client:
        result = await client.call_tool("delete_video", DELETE)
    token = str(structured(result)["confirmationUrl"]).rsplit("/", 1)[-1]
    pending = PendingActions(world.store)

    assert await pending.peek(token, principal().user_id.__class__(int=1)) is None
    taken = await pending.take(token, principal().user_id)
    assert taken is not None
    assert taken.tool == "delete_video"
    assert "Redis caching" in taken.message
    assert await pending.take(token, principal().user_id) is None

    registry = core_registry()
    spec = registry.get(taken.tool)
    assert spec is not None
    outcome = await registry.call(
        spec,
        taken.arguments,
        principal=taken.principal,
        client=ClientProfile("web"),
        runtime=world.runtime,
        request_id="web-1",
        confirmed=True,
    )
    assert isinstance(outcome, CallToolResult)
    assert structured(outcome)["deleted"] is True
    assert world.videos.deleted == [VIDEO_ID]


async def test_an_expired_link_cannot_be_used() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), mode=LEGACY) as client:
        result = await client.call_tool("delete_video", DELETE)
    token = str(structured(result)["confirmationUrl"]).rsplit("/", 1)[-1]
    world.clock.advance(LINK_TTL)

    assert await PendingActions(world.store).take(token, principal().user_id) is None


async def test_a_request_state_cannot_be_replayed() -> None:
    world = new_world()
    arguments = {"content": "Keep videos under a minute"}
    async with connected(world, principal(*SCOPES), answer=accept) as client:
        first = await client.session.call_tool("add_memory", arguments, allow_input_required=True)
        assert isinstance(first, InputRequiredResult)
        responses: dict[str, Any] = {"confirm": ElicitResult(action="accept", content={"confirm": True})}
        done = await client.session.call_tool(
            "add_memory",
            arguments,
            input_responses=responses,
            request_state=first.request_state,
            allow_input_required=True,
        )
        replayed = await client.session.call_tool(
            "add_memory",
            arguments,
            input_responses=responses,
            request_state=first.request_state,
            allow_input_required=True,
        )

    assert isinstance(done, CallToolResult)
    assert structured(done)["outcome"] == "saved"
    assert isinstance(replayed, CallToolResult)
    assert structured(replayed)["code"] == "refused"
    assert structured(replayed)["reason"] == "confirmation_used"
    assert world.memory.saved == [("Keep videos under a minute", False)]


async def test_a_request_state_for_other_arguments_is_rejected() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), answer=accept) as client:
        first = await client.session.call_tool("add_memory", {"content": "First thing"}, allow_input_required=True)
        assert isinstance(first, InputRequiredResult)
        responses: dict[str, Any] = {"confirm": ElicitResult(action="accept", content={"confirm": True})}
        with pytest.raises(MCPError, match="Invalid or expired requestState"):
            await client.session.call_tool(
                "add_memory",
                {"content": "Something else"},
                input_responses=responses,
                request_state=first.request_state,
                allow_input_required=True,
            )

    assert world.memory.saved == []


@pytest.mark.parametrize("mode", [MODERN, LEGACY])
async def test_add_memory_without_elicitation_saves_a_proposal(mode: str) -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), mode=mode) as client:
        result = await client.call_tool("add_memory", {"content": "Keep videos under a minute"})

    assert structured(result)["outcome"] == "proposed"
    assert world.memory.saved == [("Keep videos under a minute", True)]


async def test_add_memory_with_an_accepted_elicitation_saves_it_active() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), answer=accept) as client:
        result = await client.call_tool("add_memory", {"content": "Keep videos under a minute"})

    assert structured(result)["outcome"] == "saved"
    assert world.memory.saved == [("Keep videos under a minute", False)]


async def test_add_memory_declined_saves_nothing() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), answer=decline) as client:
        result = await client.call_tool("add_memory", {"content": "Keep videos under a minute"})

    assert structured(result)["outcome"] == "declined"
    assert world.memory.saved == []
