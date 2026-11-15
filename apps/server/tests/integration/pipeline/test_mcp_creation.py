from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Any, cast
from uuid import UUID

import pytest
from mcp import Client
from mcp.server.context import ServerRequestContext
from mcp_types import CallToolResult
from sqlalchemy import text
from tests.integration.context_support import SOURCE_TEXT, purge_context_data, seed_user_skill
from tests.integration.knowledge.fixture_server import FixtureSite, running_site
from tests.integration.knowledge.support import KnowledgeApi, purge_knowledge
from tests.integration.pipeline.support import PipelineEnv
from tests.scene_support import load_scene_fixture
from tests.unit.modules.generation.support import storyboard_content

from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.core.security.reauthentication import RecentAuthentications
from motionile.engine.ai.search import FakeSearchProvider, SearchResult
from motionile.engine.ai.storyboard import Storyboard
from motionile.mcp.backend.creation import CreationAdapter
from motionile.mcp.backend.wiring import build_runtime, integrations_gateway_for, media_origin
from motionile.mcp.context import Runtime
from motionile.mcp.principal import McpPrincipal
from motionile.mcp.resource_catalog import ResourceCatalog
from motionile.mcp.scopes import SCOPES
from motionile.mcp.server import McpApplication
from motionile.mcp.subscriptions import PubSub, RedisSubscriptionBus
from motionile.mcp.tools import tool_registry
from motionile.modules.generation import ResumeKind
from motionile.modules.generation.search_wiring import PROVIDER_KEY
from motionile.modules.integrations import integrations_service_for
from motionile.modules.integrations.schemas import ApiKeyCreateRequest

pytestmark = pytest.mark.slow

MODERN = "2026-07-28"
STATE_KEY = "motionile-integration-request-state-key-01"
FUNDS = 1_000
SHORT_SECONDS = 30
SCENE_MS = 7_500
DAILY_LIMIT = 900
QUERY = "How does DNS resolution work?"
WEB_HTML = (
    b"<!doctype html><html><head><title>Resolver notes</title></head><body><main><article>"
    b"<h1>Resolver notes</h1><p>Recursive resolvers cache answers for the record's time to live and ask the "
    b"authoritative servers again only when the cached answer expires, which keeps lookups fast.</p>"
    b"</article></main></body></html>"
)

type Arguments = dict[str, Any]


def no_pubsub() -> PubSub:
    raise AssertionError("subscriptions are not used by the creation tests")


def structured(result: CallToolResult) -> dict[str, Any]:
    content: object = result.structured_content
    assert isinstance(content, dict)
    return cast("dict[str, Any]", content)


def short_storyboard() -> Storyboard:
    content = storyboard_content(targetDurationMs=4 * SCENE_MS)
    for scene in content["scenes"]:
        scene["targetDurationMs"] = SCENE_MS
        scene["narration"] = " ".join(scene["narration"].split()[:18])
    return Storyboard.model_validate(content)


def custom_arguments(key: str, *, fixture: str = "default", max_credits: int = 500, **options: Any) -> Arguments:
    storyboard = short_storyboard()
    scenes = [
        load_scene_fixture(fixture if index == 0 else "default", scene.id).model_dump(mode="json", by_alias=True)
        for index, scene in enumerate(storyboard.scenes)
    ]
    return {
        "storyboard": storyboard.model_dump(mode="json", by_alias=True),
        "scenes": scenes,
        "options": options,
        "maxCredits": max_credits,
        "idempotencyKey": key,
    }


def create_arguments(key: str, *, max_credits: int = 500, **options: Any) -> Arguments:
    return {
        "query": QUERY,
        "options": {"durationSeconds": SHORT_SECONDS, **options},
        "maxCredits": max_credits,
        "idempotencyKey": key,
    }


async def key_principal(resources: Resources, user_id: UUID, daily_credit_limit: int) -> McpPrincipal:
    family_id = new_id()
    await RecentAuthentications(resources.redis_store, resources.clock).record(family_id, "sign_in")
    created = await integrations_service_for(resources).create_api_key(
        user_id,
        ApiKeyCreateRequest.model_validate(
            {"name": f"limit {daily_credit_limit}", "scopes": list(SCOPES), "dailyCreditLimit": daily_credit_limit}
        ),
        family_id=family_id,
    )
    return await integrations_gateway_for(resources).authenticate(created.key)


@dataclass
class McpEnv:
    pipeline: PipelineEnv
    runtime: Runtime
    principal: McpPrincipal

    @property
    def user_id(self) -> UUID:
        return self.pipeline.generation.primary_id

    @asynccontextmanager
    async def client(self, principal: McpPrincipal | None = None) -> AsyncGenerator[Client]:
        chosen = principal or self.principal

        def principal_of(_: ServerRequestContext[Any, Any]) -> McpPrincipal:
            return chosen

        server = McpApplication(
            registry=tool_registry(),
            runtime=self.runtime,
            resources=ResourceCatalog(self.runtime, media_origin(self.pipeline.resources.settings)),
            bus=RedisSubscriptionBus(no_pubsub, self.pipeline.resources.settings.redis.key_prefix),
            principal_of=principal_of,
            request_state_keys=[STATE_KEY],
        ).build()
        async with Client(server, mode=MODERN, raise_exceptions=True, cache=None) as client:
            yield client

    async def principal_with(self, daily_credit_limit: int) -> McpPrincipal:
        return await key_principal(self.pipeline.resources, self.user_id, daily_credit_limit)

    async def usage(self, reference_id: UUID) -> list[tuple[str, str, int, int | None]]:
        rows = await self.pipeline.generation.rows(
            "SELECT tool, status, credits, charged FROM integration_usage WHERE reference_id = :ref", ref=reference_id
        )
        return [(row[0], row[1], row[2], row[3]) for row in rows]

    async def job_count(self) -> int:
        return int(
            await self.pipeline.generation.scalar("SELECT count(*) FROM jobs WHERE user_id = :u", u=self.user_id)
        )

    async def video(self, client: Client, video_id: str) -> dict[str, Any]:
        return structured(await client.call_tool("get_video", {"videoId": video_id}))


@pytest.fixture
async def mcp_env(pipeline_env: PipelineEnv) -> AsyncIterator[McpEnv]:
    resources = pipeline_env.resources
    resources.rate_limiter.enabled = False
    base = build_runtime(resources)
    adapter = CreationAdapter(resources, base.links, service=pipeline_env.generation.service)
    runtime = replace(base, backends=replace(base.backends, creation=adapter))
    principal = await key_principal(resources, pipeline_env.generation.primary_id, DAILY_LIMIT)
    yield McpEnv(pipeline_env, runtime, principal)
    async with resources.database.transaction() as session:
        await session.execute(text("DELETE FROM integration_usage"))
        await session.execute(text("DELETE FROM api_keys"))


@dataclass
class Grounding:
    knowledge: KnowledgeApi
    site: FixtureSite


@pytest.fixture
async def grounding(mcp_env: McpEnv) -> AsyncIterator[Grounding]:
    media = mcp_env.pipeline.generation.media
    resources = media.resources
    await purge_knowledge(media.database)
    knowledge = KnowledgeApi(media)
    knowledge.rebind(allow_private_fetch=True)
    resources.shared.pop("knowledge.service", None)
    with running_site() as site:
        site.serve("/notes", WEB_HTML)
        resources.shared[PROVIDER_KEY] = FakeSearchProvider(
            {},
            fallback=lambda _query: [
                SearchResult(title="Resolver notes", url=f"{site.origin}/notes", snippet="Resolver caching")
            ],
        )
        yield Grounding(knowledge, site)
    resources.shared.pop(PROVIDER_KEY, None)
    resources.shared.pop("knowledge.service", None)
    await purge_context_data(mcp_env.pipeline.generation)
    await purge_knowledge(media.database)


async def created_and_run(env: McpEnv, client: Client, arguments: Arguments) -> dict[str, Any]:
    started = await client.call_tool("create_video", arguments)
    assert not started.is_error, started.content
    video_id = structured(started)["id"]
    await env.pipeline.runner().run(UUID(video_id))
    return await env.video(client, video_id)


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"aspects": ["16:9", "9:16"]},
        {"subtitles": True, "burnInSubtitles": True, "language": "en"},
    ],
)
async def test_create_video_completes_and_commits_the_spend(mcp_env: McpEnv, options: dict[str, Any]) -> None:
    await mcp_env.pipeline.fund(FUNDS)
    async with mcp_env.client() as client:
        video = await created_and_run(mcp_env, client, create_arguments("create-options-0001", **options))

    assert video["status"] == "completed", video["error"]
    assert len(video["renditions"]) == len(options.get("aspects", ["16:9"]))
    charged = video["credits"]["charged"]
    assert [(tool, status) for tool, status, _, _ in await mcp_env.usage(UUID(video["id"]))] == [
        ("create_video", "committed")
    ]
    assert (await mcp_env.usage(UUID(video["id"])))[0][3] == charged
    assert await mcp_env.pipeline.generation.wallet(mcp_env.user_id) == (FUNDS - charged, 0)


async def test_create_video_grounded_in_sources_web_search_and_a_pinned_skill(
    mcp_env: McpEnv, grounding: Grounding
) -> None:
    await mcp_env.pipeline.fund(FUNDS)
    source = await grounding.knowledge.ingest_upload("dns.md", SOURCE_TEXT, title="DNS field notes")
    assert source["status"] == "ready", source
    skill = await seed_user_skill(mcp_env.pipeline.generation.database, mcp_env.user_id)
    async with mcp_env.client() as client:
        video = await created_and_run(
            mcp_env,
            client,
            create_arguments(
                "create-grounded-0001",
                sourceIds=[str(source["id"])],
                webSearch="on",
                pinnedSkillIds=[str(skill.skill_id)],
                showSourcesCard=True,
            ),
        )

    assert video["status"] == "completed", video["error"]
    assert {item["title"] for item in video["usedSources"]} == {"DNS field notes", "Resolver notes"}
    assert "my-diagrams" in {item["slug"] for item in video["usedSkills"]}


async def test_review_storyboard_edit_regenerate_and_approve_through_the_tools(mcp_env: McpEnv) -> None:
    env = mcp_env
    await env.pipeline.fund(FUNDS)
    runner = env.pipeline.runner()
    async with env.client() as client:
        started = structured(
            await client.call_tool("create_video", create_arguments("review-0001", reviewStoryboard=True))
        )
        video_id = started["id"]
        assert started["reviewStoryboard"] is True
        await runner.run(UUID(video_id))
        assert (await env.video(client, video_id))["status"] == "awaiting_approval"

        shown = structured(await client.call_tool("get_storyboard", {"videoId": video_id}))
        content = shown["content"]
        content["scenes"][0]["visualBrief"] = "A resolver asking root, TLD and authoritative servers in turn"
        edited = await client.call_tool(
            "update_storyboard", {"videoId": video_id, "expectedVersion": shown["version"], "content": content}
        )
        assert not edited.is_error, edited.content
        stale = await client.call_tool("approve_storyboard", {"videoId": video_id, "expectedVersion": shown["version"]})
        assert stale.is_error

        replanned = await client.call_tool(
            "regenerate_storyboard", {"videoId": video_id, "instructions": "Use a phone book analogy"}
        )
        assert not replanned.is_error, replanned.content
        assert env.pipeline.generation.dispatch.resumes[-1] == (
            UUID(video_id),
            ResumeKind.REGENERATE,
            "Use a phone book analogy",
        )
        await runner.resume(UUID(video_id), ResumeKind.REGENERATE, "Use a phone book analogy")
        fresh = structured(await client.call_tool("get_storyboard", {"videoId": video_id}))
        assert fresh["version"] > structured(edited)["version"]

        approved = await client.call_tool(
            "approve_storyboard", {"videoId": video_id, "expectedVersion": fresh["version"]}
        )
        assert not approved.is_error, approved.content
        await runner.resume(UUID(video_id), ResumeKind.APPROVE, None)
        video = await env.video(client, video_id)

    assert video["status"] == "completed", video["error"]
    assert [status for _, status, _, _ in await env.usage(UUID(video_id))] == ["committed"]


async def test_an_estimate_above_max_credits_reserves_nothing(mcp_env: McpEnv) -> None:
    await mcp_env.pipeline.fund(FUNDS)
    async with mcp_env.client() as client:
        result = await client.call_tool("create_video", create_arguments("too-cheap-0001", max_credits=1))

    body = structured(result)
    assert (body["code"], body["reason"]) == ("limit_exceeded", "max_credits_exceeded")
    assert await mcp_env.job_count() == 0
    assert await mcp_env.pipeline.generation.wallet(mcp_env.user_id) == (FUNDS, 0)


async def test_the_daily_credit_limit_refuses_with_the_remaining_amount(mcp_env: McpEnv) -> None:
    await mcp_env.pipeline.fund(FUNDS)
    tight = await mcp_env.principal_with(5)
    async with mcp_env.client(tight) as client:
        created = await client.call_tool("create_video", create_arguments("over-limit-0001"))
        custom = await client.call_tool("render_custom_video", custom_arguments("over-limit-0002"))

    for result in (created, custom):
        body = structured(result)
        assert (body["code"], body["remaining"]) == ("limit_exceeded", 5)
    assert await mcp_env.job_count() == 0
    assert await mcp_env.pipeline.generation.wallet(mcp_env.user_id) == (FUNDS, 0)


async def test_a_valid_custom_render_completes_as_an_mcp_job(mcp_env: McpEnv) -> None:
    await mcp_env.pipeline.fund(FUNDS)
    async with mcp_env.client() as client:
        estimate = structured(
            await client.call_tool(
                "estimate",
                {"request": {"kind": "custom", "options": {"durationSeconds": 30, "aspects": ["16:9"]}}},
            )
        )
        started = structured(await client.call_tool("render_custom_video", custom_arguments("custom-ok-0001")))
        assert started["kind"] == "custom"
        assert started["pollAfterSeconds"] == 10
        assert started["reservedCredits"] == estimate["credits"]
        await mcp_env.pipeline.runner().run(UUID(started["id"]))
        video = await mcp_env.video(client, started["id"])

    assert video["status"] == "completed", video["error"]
    assert 0 < video["credits"]["charged"] <= video["credits"]["reserved"]
    job = await mcp_env.pipeline.job(UUID(started["id"]))
    assert job["source"] == "mcp"
    assert [status for _, status, _, _ in await mcp_env.usage(UUID(started["id"]))] == ["committed"]


async def test_an_invalid_custom_render_is_rejected_with_a_report_and_no_charge(mcp_env: McpEnv) -> None:
    await mcp_env.pipeline.fund(FUNDS)
    async with mcp_env.client() as client:
        result = await client.call_tool(
            "render_custom_video", custom_arguments("custom-broken-0001", fixture="broken-syntax")
        )

    body = structured(result)
    assert (body["code"], body["reason"]) == ("validation_failed", "submission_invalid")
    assert body["problemCount"] >= 1
    assert all("code" in item for item in body["errors"])
    assert await mcp_env.job_count() == 0
    assert await mcp_env.pipeline.generation.wallet(mcp_env.user_id) == (FUNDS, 0)


async def test_auto_repair_reserves_the_repair_estimate(mcp_env: McpEnv) -> None:
    await mcp_env.pipeline.fund(FUNDS)
    quote_options = {"durationSeconds": 30, "aspects": ["16:9"]}
    async with mcp_env.client() as client:
        plain = structured(
            await client.call_tool("estimate", {"request": {"kind": "custom", "options": quote_options}})
        )
        repaired = structured(
            await client.call_tool(
                "estimate", {"request": {"kind": "custom", "options": {**quote_options, "autoRepair": True}}}
            )
        )
        started = structured(
            await client.call_tool("render_custom_video", custom_arguments("custom-repair-0001", autoRepair=True))
        )

    assert repaired["credits"] > plain["credits"]
    assert repaired["breakdown"]["repairCredits"] == repaired["credits"] - plain["credits"]
    assert started["reservedCredits"] == repaired["credits"]
    assert [(tool, amount) for tool, _, amount, _ in await mcp_env.usage(UUID(started["id"]))] == [
        ("render_custom_video", repaired["credits"])
    ]


async def test_every_creating_tool_is_idempotent(mcp_env: McpEnv) -> None:
    env = mcp_env
    await env.pipeline.fund(FUNDS)
    async with env.client() as client:
        parent = await created_and_run(env, client, create_arguments("idem-parent-0001"))
        assert parent["status"] == "completed", parent["error"]
        calls: list[tuple[str, Arguments]] = [
            ("create_video", create_arguments("idem-create-0001")),
            ("render_custom_video", custom_arguments("idem-custom-0001")),
            (
                "revise_video",
                {
                    "videoId": parent["id"],
                    "instructions": "Make the ending shorter",
                    "maxCredits": 500,
                    "idempotencyKey": "idem-revise-0001",
                },
            ),
        ]
        for name, arguments in calls:
            before = await env.job_count()
            first = await client.call_tool(name, arguments)
            second = await client.call_tool(name, arguments)
            assert not first.is_error, (name, first.content)
            assert structured(first) == structured(second), name
            assert await env.job_count() == before + 1, name
            assert len(await env.usage(UUID(structured(first)["id"]))) == 1, name
            await env.pipeline.cancel(UUID(structured(first)["id"]))
        reused = await client.call_tool("create_video", {**create_arguments("idem-create-0001"), "maxCredits": 499})

    assert reused.is_error
