from typing import Any, cast
from uuid import UUID

import pytest
from mcp_types import CallToolResult, ResourceLink, TextContent
from tests.fakes.mcp import (
    OTHER_USER_ID,
    PUBLICATION_ID,
    SIGNED_URL,
    SOURCE_ID,
    VIDEO_ID,
    FakeVideos,
    principal,
)
from tests.unit.mcp_server.support import LEGACY, MODERN, connected, new_world

from motionile.mcp.models.videos import VideoDetail
from motionile.mcp.scopes import SCOPES

READ_CALLS: list[tuple[str, dict[str, Any]]] = [
    ("list_categories", {}),
    ("search_topics", {"query": "redis caching"}),
    ("get_topic", {"category": "computing", "subcategory": "databases", "topic": "redis-caching"}),
    ("list_styles", {}),
    ("list_skills", {}),
    ("get_skill", {"slug": "minimal-dark"}),
    ("get_authoring_guide", {"section": "storyboard_schema"}),
    ("list_voices", {"language": "en"}),
    ("get_credits", {}),
    ("estimate", {"request": {"kind": "publish", "publicationId": str(PUBLICATION_ID)}}),
    ("list_videos", {"status": "completed"}),
    ("get_video", {"videoId": str(VIDEO_ID)}),
    ("list_sources", {}),
    ("get_source", {"sourceId": str(SOURCE_ID)}),
    ("list_memories", {}),
    ("list_connected_accounts", {}),
    ("get_publication", {"publicationId": str(PUBLICATION_ID)}),
]


class BrokenVideos(FakeVideos):
    async def get(self, user_id: UUID, video_id: UUID) -> VideoDetail:
        del user_id, video_id
        raise RuntimeError("database password is hunter2")


def structured(result: CallToolResult) -> dict[str, Any]:
    content: object = result.structured_content
    assert isinstance(content, dict)
    return cast("dict[str, Any]", content)


@pytest.mark.parametrize("mode", [MODERN, LEGACY])
@pytest.mark.parametrize(("name", "arguments"), READ_CALLS)
async def test_every_read_tool_returns_content_matching_its_schema(
    name: str, arguments: dict[str, Any], mode: str
) -> None:
    async with connected(new_world(), principal(*SCOPES), mode=mode) as client:
        result = await client.call_tool(name, arguments)

    assert not result.is_error, result.content
    assert isinstance(result.content[0], TextContent)
    assert result.content[0].text
    assert structured(result)


async def test_a_playable_video_comes_with_resource_links_and_signed_urls_only() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        result = await client.call_tool("get_video", {"videoId": str(VIDEO_ID)})

    links = [block for block in result.content if isinstance(block, ResourceLink)]
    assert any(link.mime_type == "video/mp4" and str(link.uri) == SIGNED_URL for link in links)
    assert structured(result)["renditions"][0]["url"] == SIGNED_URL


async def test_a_missing_record_is_a_not_found_tool_error() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES)) as client:
        result = await client.call_tool("get_video", {"videoId": str(UUID(int=7))})

    assert result.is_error
    assert structured(result)["code"] == "not_found"
    assert structured(result)["reason"] == "job_not_found"


async def test_another_users_video_is_not_found() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES, user_id=OTHER_USER_ID)) as client:
        result = await client.call_tool("cancel_video", {"videoId": str(VIDEO_ID)})

    assert structured(result)["code"] == "not_found"
    assert world.videos.cancelled == []


async def test_invalid_arguments_are_a_validation_tool_error_with_field_paths() -> None:
    async with connected(new_world(), principal(*SCOPES)) as client:
        short = await client.call_tool("search_topics", {"query": "a"})
        extra = await client.call_tool("list_categories", {"unexpected": True})

    assert structured(short)["code"] == "validation_failed"
    assert structured(short)["errors"][0]["field"] == "arguments.query"
    assert structured(extra)["code"] == "validation_failed"


async def test_an_unexpected_failure_hides_its_details() -> None:
    world = new_world(videos=BrokenVideos())
    async with connected(world, principal(*SCOPES)) as client:
        result = await client.call_tool("get_video", {"videoId": str(VIDEO_ID)})

    body = structured(result)
    assert body["code"] == "internal_error"
    assert body["requestId"]
    assert "hunter2" not in str(result.model_dump())


async def test_a_rate_limited_principal_gets_a_tool_error_with_retry_after() -> None:
    world = new_world()
    world.throttle.limited["mcp.read"] = 42
    async with connected(world, principal(*SCOPES)) as client:
        result = await client.call_tool("list_categories", {})

    assert structured(result)["code"] == "rate_limited"
    assert structured(result)["retryAfterSeconds"] == 42


async def test_write_tools_also_apply_the_web_rate_limit() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES)) as client:
        await client.call_tool("cancel_video", {"videoId": str(VIDEO_ID)})

    assert [policy for policy, _ in world.throttle.hits] == ["mcp.read", "jobs.write"]


async def test_writes_are_audited_and_reads_are_not() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES)) as client:
        await client.call_tool("list_videos", {})
        await client.call_tool("cancel_video", {"videoId": str(VIDEO_ID)})

    assert [(action, target) for action, target, _ in world.audit.entries] == [
        ("mcp.cancel_video", ("job", str(VIDEO_ID)))
    ]
    assert ("list_videos", "ok") in world.metrics.calls


async def test_add_source_url_hands_the_url_to_the_ingestion_path() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES)) as client:
        result = await client.call_tool("add_source_url", {"url": "https://example.com/guide"})

    assert structured(result)["status"] == "pending"
    assert world.knowledge.added == ["https://example.com/guide"]


async def test_draft_publication_never_posts() -> None:
    world = new_world()
    async with connected(world, principal(*SCOPES)) as client:
        result = await client.call_tool(
            "draft_publication",
            {"videoId": str(VIDEO_ID), "accountIds": ["0199eb00-0000-7000-8000-0000000000f1"]},
        )

    assert structured(result)["status"] == "draft"
    assert world.publishing.published == []


async def test_list_videos_for_another_user_is_empty() -> None:
    async with connected(new_world(), principal(*SCOPES, user_id=OTHER_USER_ID)) as client:
        result = await client.call_tool("list_videos", {})

    assert structured(result)["videos"] == []
