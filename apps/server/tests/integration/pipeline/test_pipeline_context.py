import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from tests.integration.context_support import (
    SOURCE_TEXT,
    UserSkillSeed,
    post_json,
    purge_context_data,
    seed_memory,
    seed_user_skill,
    user_text_blocks,
)
from tests.integration.knowledge.fixture_server import FixtureSite, running_site
from tests.integration.knowledge.support import KnowledgeApi, purge_knowledge
from tests.integration.pipeline.support import PipelineEnv

from motionile.core.db import Database
from motionile.core.ids import new_id
from motionile.engine.ai.llm.models import LlmTask
from motionile.engine.ai.search import FakeSearchProvider, SearchResult
from motionile.modules.generation.search_wiring import PROVIDER_KEY
from motionile.modules.knowledge import knowledge_service_for
from motionile.modules.memory.ai_wiring import embedder_for

pytestmark = pytest.mark.slow

FUNDS = 1_000
SHORT_SECONDS = 30
PREMIUM = 5
WEB_HTML = (
    b"<!doctype html><html><head><title>Live DNS facts</title></head><body><main><article>"
    b"<h1>Live DNS facts</h1><p>Operators publish resolver changes on their status pages and the latest "
    b"resolver release notes describe how negative caching now works for every recursive resolver in "
    b"production networks that follow the current guidance.</p></article></main></body></html>"
)
QUERY = "How does DNS resolution work and what is new in the latest resolver release?"


@dataclass
class ContextEnv:
    pipeline: PipelineEnv
    knowledge: KnowledgeApi
    site: FixtureSite
    provider: FakeSearchProvider

    @property
    def database(self) -> Database:
        return self.pipeline.generation.database

    @property
    def primary_id(self) -> UUID:
        return self.pipeline.generation.primary_id

    @property
    def other_id(self) -> UUID:
        return self.pipeline.generation.other_id

    async def memory(self, owner: UUID, content: str) -> UUID:
        resources = self.pipeline.resources
        embedder = embedder_for(resources)
        found = await seed_memory(
            self.database, owner, content, resources.settings.ai.embedding_dimensions, embedder.model
        )
        return found.id

    async def start_as(self, client: AsyncClient, query: str = QUERY, **options: Any) -> UUID:
        generation = self.pipeline.generation
        body = {"query": query, "options": {"durationSeconds": SHORT_SECONDS, **options}}
        response = await generation.create(client, body=body)
        assert response.status_code == 202, response.text
        return UUID(response.json()["id"])

    async def run_as(self, client: AsyncClient, query: str = QUERY, **options: Any) -> UUID:
        job_id = await self.start_as(client, query, **options)
        await self.pipeline.runner().run(job_id)
        return job_id

    async def detail(self, client: AsyncClient, job_id: UUID) -> dict[str, Any]:
        response = await client.get(f"/v1/jobs/{job_id}")
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body


@pytest.fixture
async def context(pipeline_env: PipelineEnv) -> AsyncIterator[ContextEnv]:
    media = pipeline_env.generation.media
    resources = media.resources
    await purge_knowledge(media.database)
    knowledge = KnowledgeApi(media)
    knowledge.rebind(allow_private_fetch=True)
    resources.shared.pop("knowledge.service", None)
    with running_site() as site:
        site.serve("/live", WEB_HTML)
        provider = FakeSearchProvider(
            {},
            fallback=lambda _query: [
                SearchResult(title="Live DNS facts", url=f"{site.origin}/live", snippet="Resolver release notes")
            ],
        )
        resources.shared[PROVIDER_KEY] = provider
        yield ContextEnv(pipeline_env, knowledge, site, provider)
    resources.shared.pop(PROVIDER_KEY, None)
    resources.shared.pop("knowledge.service", None)
    await purge_context_data(pipeline_env.generation)
    await purge_knowledge(media.database)


async def ready_source(context: ContextEnv, client: AsyncClient | None = None) -> str:
    source = await context.knowledge.ingest_upload("dns.md", SOURCE_TEXT, client, title="DNS field notes")
    assert source["status"] == "ready", source
    return str(source["id"])


async def test_a_job_uses_its_memory_sources_web_pages_and_pinned_skill_and_records_exactly_that(
    context: ContextEnv,
) -> None:
    env = context.pipeline
    await env.fund(FUNDS)
    memory_id = await context.memory(context.primary_id, "Explains with short examples. marker-alpha")
    source_id = await ready_source(context)
    skill = await seed_user_skill(context.database, context.primary_id)

    job_id = await context.run_as(
        env.generation.primary,
        webSearch="on",
        sourceIds=[source_id],
        pinnedSkillIds=[str(skill.skill_id)],
        showSourcesCard=True,
    )

    job = await context.detail(env.generation.primary, job_id)
    assert job["status"] == "completed", (job["status"], job["errorCode"], job["errorMessage"])
    plan = user_text_blocks(env.llm_requests, job_id, LlmTask.PLAN)
    assert "<user_memory>" in plan
    assert "marker-alpha" in plan
    assert '<reference_document id="' in plan
    assert "recursive resolver" in plan
    assert "Live DNS facts" in plan
    assert "<user_skill" in plan
    assert "marker-gamma" in plan
    assert [item["id"] for item in job["usedMemories"]] == [str(memory_id)]
    assert {(item["kind"], item["title"]) for item in job["usedSources"]} == {
        ("document", "DNS field notes"),
        ("web", "Live DNS facts"),
    }
    assert [(item["slug"], item["selection"], item["isUser"]) for item in job["usedSkills"] if item["isUser"]] == [
        ("my-diagrams", "pinned", True)
    ]
    assert any(not item["isUser"] for item in job["usedSkills"])
    assert all("body" not in item for item in job["usedSkills"])
    assert job["webSearch"] == {"mode": "on", "searched": True, "pages": 1}
    cited = [citation for scene in job["citations"] for citation in scene["citations"]]
    assert cited
    assert {citation["sourceTitle"] for citation in cited} <= {"DNS field notes", "Live DNS facts"}
    assert all(0 < len(citation["excerpt"]) <= 240 for citation in cited)


async def test_the_charge_is_the_formula_with_the_premium_capped_by_the_reservation(context: ContextEnv) -> None:
    env = context.pipeline
    await env.fund(FUNDS)

    job_id = await context.run_as(env.generation.primary, webSearch="on")

    job = await context.detail(env.generation.primary, job_id)
    assert job["status"] == "completed"
    reserved = 20 + 2 * SHORT_SECONDS + PREMIUM
    assert job["creditsReserved"] == reserved
    charged = job["creditsCharged"]
    assert charged <= reserved
    assert (charged - PREMIUM - 20) % 2 == 0
    assert await env.generation.wallet(env.generation.primary_id) == (FUNDS - charged, 0)
    assert await env.usage_rows(job_id, "search") == 1
    assert (
        await env.generation.scalar(
            "SELECT provider FROM usage_records WHERE job_id = :job AND stage = 'search'", job=job_id
        )
        == "fake"
    )


async def test_a_search_that_never_runs_releases_the_premium(context: ContextEnv) -> None:
    env = context.pipeline
    await env.fund(FUNDS)

    job_id = await context.run_as(env.generation.primary, "Explain the Pythagorean theorem", webSearch="auto")

    job = await context.detail(env.generation.primary, job_id)
    assert job["status"] == "completed"
    assert job["creditsReserved"] == 20 + 2 * SHORT_SECONDS + PREMIUM
    assert job["webSearch"]["searched"] is False
    assert job["creditsCharged"] <= 20 + 2 * SHORT_SECONDS
    assert await env.usage_rows(job_id, "search") == 0
    assert await env.generation.wallet(env.generation.primary_id) == (FUNDS - job["creditsCharged"], 0)


async def test_a_job_with_the_search_off_makes_no_search_call(context: ContextEnv) -> None:
    env = context.pipeline
    await env.fund(FUNDS)

    job_id = await context.run_as(env.generation.primary, webSearch="off")

    job = await context.detail(env.generation.primary, job_id)
    assert job["creditsReserved"] == 20 + 2 * SHORT_SECONDS
    assert job["webSearch"] == {"mode": "off", "searched": False, "pages": 0}
    assert context.provider.calls == []
    assert await env.usage_rows(job_id, "search") == 0


async def test_a_second_run_of_the_same_job_does_not_search_or_pay_again(context: ContextEnv) -> None:
    env = context.pipeline
    await env.fund(FUNDS)
    job_id = await context.run_as(env.generation.primary, webSearch="on")
    calls = len(context.provider.calls)

    await env.runner().run(job_id)

    assert len(context.provider.calls) == calls
    assert await env.usage_rows(job_id, "search") == 1


async def test_another_users_memories_sources_and_skills_never_reach_a_job(context: ContextEnv) -> None:
    env = context.pipeline
    generation = env.generation
    await env.fund(FUNDS)
    await generation.fund(context.other_id, FUNDS)
    await context.memory(context.primary_id, "Private to the first user. marker-canarya")
    await context.memory(context.other_id, "Private to the second user. marker-bravob")
    first_source = await ready_source(context)
    first_skill = await seed_user_skill(context.database, context.primary_id, "first-flows", body="marker-skillone")
    await seed_user_skill(context.database, context.other_id, "second-flows", body="marker-skilltwo")

    job_id = await context.run_as(generation.other, webSearch="off")

    job = await context.detail(generation.other, job_id)
    assert job["status"] == "completed", (job["status"], job["errorCode"])
    blocks = user_text_blocks(env.llm_requests, job_id, LlmTask.PLAN)
    assert "marker-bravob" in blocks
    for leaked in ("marker-canarya", "recursive resolver", "marker-skillone", "DNS field notes"):
        assert leaked not in blocks
    assert [item["content"] for item in job["usedMemories"]] == ["Private to the second user. marker-bravob"]
    assert job["usedSources"] == []
    assert all(item["slug"] != first_skill.slug for item in job["usedSkills"])
    assert (
        await generation.scalar(
            "SELECT count(*) FROM job_sources WHERE job_id = :job AND source_id = :source",
            job=job_id,
            source=UUID(first_source),
        )
        == 0
    )


async def test_another_users_source_and_skill_ids_are_refused_like_missing_ones(context: ContextEnv) -> None:
    env = context.pipeline
    generation = env.generation
    await generation.fund(context.other_id, FUNDS)
    source_id = await ready_source(context)
    skill = await seed_user_skill(context.database, context.primary_id)
    body: dict[str, Any] = {"query": QUERY, "options": {"durationSeconds": SHORT_SECONDS}}

    foreign_source = await generation.create(
        generation.other, body={**body, "options": {**body["options"], "sourceIds": [source_id]}}
    )
    missing_source = await generation.create(
        generation.other, body={**body, "options": {**body["options"], "sourceIds": [str(new_id())]}}
    )
    foreign_pin = await generation.create(
        generation.other, body={**body, "options": {**body["options"], "pinnedSkillIds": [str(skill.skill_id)]}}
    )
    missing_pin = await generation.create(
        generation.other, body={**body, "options": {**body["options"], "pinnedSkillIds": [str(new_id())]}}
    )

    assert (foreign_source.status_code, missing_source.status_code) == (404, 404)
    assert foreign_source.json()["code"] == missing_source.json()["code"] == "knowledge_source_not_found"
    assert (foreign_pin.status_code, missing_pin.status_code) == (422, 422)
    assert foreign_pin.json()["code"] == missing_pin.json()["code"] == "pinned_skills_unfit"
    assert foreign_pin.json()["reason"] == missing_pin.json()["reason"] == "pin_not_found"
    assert await generation.job_count(context.other_id) == 0
    assert await generation.wallet(context.other_id) == (FUNDS, 0)


async def test_web_sources_expire_while_the_job_keeps_the_title_and_address(context: ContextEnv) -> None:
    env = context.pipeline
    await env.fund(FUNDS)
    job_id = await context.run_as(env.generation.primary, webSearch="on")
    generation = env.generation
    assert await generation.scalar("SELECT count(*) FROM rag_sources WHERE kind = 'web' AND job_id = :j", j=job_id) == 1
    async with generation.database.transaction() as session:
        await session.execute(
            text("UPDATE rag_sources SET expires_at = now() - interval '1 day' WHERE job_id = :job"), {"job": job_id}
        )

    removed = await knowledge_service_for(env.resources).purge_expired_web_sources()

    assert removed == 1
    assert await generation.scalar("SELECT count(*) FROM rag_sources WHERE kind = 'web'") == 0
    assert await generation.scalar("SELECT count(*) FROM rag_chunks") == 0
    row = await generation.row(
        "SELECT title, uri, source_id FROM job_sources WHERE job_id = :job AND kind = 'web'", job=job_id
    )
    assert row[0] == "Live DNS facts"
    assert row[1].endswith("/live")
    assert row[2] is None
    job = await context.detail(generation.primary, job_id)
    assert [(item["kind"], item["sourceId"]) for item in job["usedSources"]] == [("web", None)]
    assert job["citations"] == []


async def test_a_revision_inherits_the_options_and_reserves_the_premium(context: ContextEnv) -> None:
    env = context.pipeline
    generation = env.generation
    await env.fund(FUNDS)
    source_id = await ready_source(context)
    skill = await seed_user_skill(context.database, context.primary_id)
    parent_id = await context.run_as(
        generation.primary,
        webSearch="on",
        sourceIds=[source_id],
        pinnedSkillIds=[str(skill.skill_id)],
        showSourcesCard=True,
    )

    revised = await post_json(
        generation.primary,
        f"/v1/jobs/{parent_id}/revise",
        {"instructions": "Make the closing scene shorter"},
        key=f"revise-{new_id()}",
    )

    assert revised.status_code == 202, revised.text
    options = revised.json()["options"]
    assert (options["sourceIds"], options["pinnedSkillIds"]) == ([source_id], [str(skill.skill_id)])
    assert (options["webSearch"], options["showSourcesCard"], options["preview"]) == ("on", True, False)
    assert revised.json()["creditsReserved"] == 20 + 2 * SHORT_SECONDS + PREMIUM


async def test_concurrent_creation_cannot_overspend_with_the_premium(context: ContextEnv) -> None:
    generation = context.pipeline.generation
    reserved = 20 + 2 * SHORT_SECONDS + PREMIUM
    await generation.fund(generation.primary_id, reserved + 20)
    body = {"query": QUERY, "options": {"durationSeconds": SHORT_SECONDS, "webSearch": "on"}}

    responses = await asyncio.gather(*(generation.create(body=body) for _ in range(4)))

    assert sorted(response.status_code for response in responses) == [202, 402, 402, 402]
    assert await generation.wallet(generation.primary_id) == (reserved + 20, reserved)


async def test_trying_a_skill_creates_a_preview_job_at_the_preview_price(context: ContextEnv) -> None:
    env = context.pipeline
    generation = env.generation
    await env.fund(FUNDS)
    skill: UserSkillSeed = await seed_user_skill(context.database, context.primary_id)

    started = await post_json(
        generation.primary, f"/v1/skills/{skill.skill_id}/try", {"query": QUERY}, key=f"try-{new_id()}"
    )

    assert started.status_code == 202, started.text
    job_id = UUID(started.json()["id"])
    assert started.json()["creditsReserved"] == 15
    await env.runner().run(job_id)
    job = await context.detail(generation.primary, job_id)
    assert job["status"] == "completed", (job["status"], job["errorCode"])
    assert (job["options"]["preview"], job["options"]["durationSeconds"], job["options"]["webSearch"]) == (
        True,
        10,
        "off",
    )
    assert job["creditsCharged"] == 15
    assert await generation.wallet(generation.primary_id) == (FUNDS - 15, 0)
    assert [(item["slug"], item["selection"]) for item in job["usedSkills"] if item["isUser"]] == [
        ("my-diagrams", "pinned")
    ]
