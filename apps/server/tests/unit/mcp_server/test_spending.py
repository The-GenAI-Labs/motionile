from typing import Any, cast

from mcp_types import CallToolResult
from tests.fakes.mcp import PUBLICATION_ID, PUBLISH_CREDITS, FakePublishing, FakeSpend, principal
from tests.unit.mcp_server.support import accept, connected, new_world

from motionile.mcp.scopes import SCOPES


def publish_args(max_credits: int = 50, key: str = "publish-key-0001") -> dict[str, Any]:
    return {"publicationId": str(PUBLICATION_ID), "maxCredits": max_credits, "idempotencyKey": key}


def structured(result: CallToolResult) -> dict[str, Any]:
    content: object = result.structured_content
    assert isinstance(content, dict)
    return cast("dict[str, Any]", content)


async def test_publish_after_confirmation_reserves_against_the_daily_limit() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), answer=accept) as client:
        result = await client.call_tool("publish", publish_args())

    assert structured(result)["outcome"] == "publishing"
    assert world.publishing.published == [(PUBLICATION_ID, 50)]
    assert world.spend.reservations == [("publish", "publication", PUBLICATION_ID, PUBLISH_CREDITS)]


async def test_an_estimate_above_max_credits_reserves_nothing() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), answer=accept) as client:
        result = await client.call_tool("publish", publish_args(max_credits=PUBLISH_CREDITS - 1))

    body = structured(result)
    assert body["code"] == "limit_exceeded"
    assert body["reason"] == "max_credits_exceeded"
    assert body["estimate"] == PUBLISH_CREDITS
    assert world.publishing.published == []
    assert world.spend.reservations == []


async def test_the_daily_limit_refuses_with_the_remaining_amount() -> None:
    world = new_world(spend=FakeSpend(remaining_credits=5))
    async with connected(world, principal(*SCOPES), answer=accept) as client:
        result = await client.call_tool("publish", publish_args())

    body = structured(result)
    assert body["code"] == "limit_exceeded"
    assert body["remaining"] == 5
    assert world.publishing.published == []


async def test_a_daily_limit_hit_at_reservation_time_is_a_limit_error() -> None:
    world = new_world(spend=FakeSpend(remaining_credits=None, reserve_limit=5))
    async with connected(world, principal(*SCOPES), answer=accept) as client:
        result = await client.call_tool("publish", publish_args())

    body = structured(result)
    assert body["code"] == "limit_exceeded"
    assert body["remaining"] == 5
    assert world.publishing.published == []
    assert world.spend.reservations == []


async def test_a_repeated_idempotency_key_returns_the_first_result() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES), answer=accept) as client:
        first = await client.call_tool("publish", publish_args())
        world.publishing.status = "draft"
        second = await client.call_tool("publish", publish_args())

    assert structured(first) == structured(second)
    assert len(world.publishing.published) == 1


async def test_an_invalid_draft_is_not_published() -> None:
    world = new_world(publishing=FakePublishing(valid=False))
    async with connected(world, principal(*SCOPES), answer=accept) as client:
        result = await client.call_tool("publish", publish_args())

    assert structured(result)["code"] == "validation_failed"
    assert world.publishing.published == []


async def test_get_credits_reports_the_remaining_daily_limit() -> None:
    world = new_world(spend=FakeSpend(remaining_credits=60))
    async with connected(world, principal(*SCOPES, limit=100)) as client:
        result = await client.call_tool("get_credits", {})

    assert structured(result)["dailyLimit"] == {"limit": 100, "remaining": 60}


async def test_estimate_reports_whether_the_daily_limit_fits() -> None:
    world = new_world(spend=FakeSpend(remaining_credits=10))
    async with connected(world, principal(*SCOPES)) as client:
        result = await client.call_tool(
            "estimate", {"request": {"kind": "publish", "publicationId": str(PUBLICATION_ID)}}
        )

    body = structured(result)
    assert body["credits"] == PUBLISH_CREDITS
    assert body["fitsDailyLimit"] is False
    assert body["remainingDailyCredits"] == 10
