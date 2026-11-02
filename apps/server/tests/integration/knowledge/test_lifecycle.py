from datetime import timedelta
from typing import Any, cast
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.integration.knowledge.fixture_server import FixtureSite
from tests.integration.knowledge.support import BASE, KnowledgeApi
from tests.integration.test_auth import csrf
from tests.unit.engine.ai.rag.documents import LONG_PARAGRAPH, html_page

from motionile.core.clock import FrozenClock
from motionile.modules.knowledge import WebPage
from motionile.modules.knowledge.domain import FailureCode, IngestFailure
from motionile.modules.knowledge.factory import build_knowledge_service, ingestion_runner_for
from motionile.modules.knowledge.fetcher import RedisDomainLimiter
from motionile.modules.knowledge.hooks import export_user_knowledge, purge_user_knowledge
from motionile.modules.knowledge.service import KnowledgeService
from motionile.modules.media import knowledge_document_key, user_knowledge_prefix

ARTICLE = html_page(f"<main><h1>Tides</h1><p>{LONG_PARAGRAPH}</p></main>", title="Tides")
NOTES = ("# Notes\n\n" + "\n\n".join(f"## Topic {index}\n\n{LONG_PARAGRAPH}" for index in range(3))).encode()


def exported(payload: object) -> list[dict[str, Any]]:
    return cast("dict[str, Any]", payload)["sources"]


def discard(session: AsyncSession, source_id: UUID) -> None:
    del session, source_id


def service_for(api: KnowledgeApi) -> KnowledgeService:
    return build_knowledge_service(api.resources, discard)


async def test_deleting_a_document_removes_its_chunks_row_asset_and_stored_file(knowledge_api: KnowledgeApi) -> None:
    source = await knowledge_api.ingest_upload("notes.md", NOTES)
    key = knowledge_document_key(knowledge_api.primary_id, UUID(source["id"]), "md")
    assert await knowledge_api.media.storage.exists(key)
    assert await knowledge_api.scalar("SELECT count(*) FROM rag_chunks") > 0

    response = await knowledge_api.primary.delete(f"{BASE}/{source['id']}", headers=csrf(knowledge_api.primary))

    assert response.status_code == 204
    assert await knowledge_api.scalar("SELECT count(*) FROM rag_sources") == 0
    assert await knowledge_api.scalar("SELECT count(*) FROM rag_chunks") == 0
    assert await knowledge_api.scalar("SELECT count(*) FROM assets WHERE kind = 'knowledge_document'") == 0
    assert not await knowledge_api.media.storage.exists(key)


async def test_deleting_a_url_source_removes_its_chunks(knowledge_api: KnowledgeApi, fixture_site: FixtureSite) -> None:
    source = await knowledge_api.ingest_url(fixture_site.serve("/delete-me", ARTICLE))

    response = await knowledge_api.primary.delete(f"{BASE}/{source['id']}", headers=csrf(knowledge_api.primary))

    assert response.status_code == 204
    assert await knowledge_api.scalar("SELECT count(*) FROM rag_chunks") == 0
    again = await knowledge_api.primary.delete(f"{BASE}/{source['id']}", headers=csrf(knowledge_api.primary))
    assert again.status_code == 404


async def test_another_users_source_is_not_found_by_every_route(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    mine = await knowledge_api.ingest_url(fixture_site.serve("/mine", ARTICLE))
    other = knowledge_api.other
    path = f"{BASE}/{mine['id']}"

    responses = [
        await other.get(path),
        await other.get(f"{path}/preview"),
        await other.post(f"{path}/refresh", headers=csrf(other)),
        await other.delete(path, headers=csrf(other)),
    ]
    listing = await other.get(BASE)

    assert [response.status_code for response in responses] == [404, 404, 404, 404]
    assert {response.json()["code"] for response in responses} == {"knowledge_source_not_found"}
    assert listing.json()["items"] == []
    assert await knowledge_api.scalar("SELECT count(*) FROM rag_sources") == 1


async def test_unknown_ids_are_not_found_and_malformed_ids_are_rejected(knowledge_api: KnowledgeApi) -> None:
    unknown = await knowledge_api.primary.get(f"{BASE}/0199eb00-0000-7000-8000-0000000000a1")
    malformed = await knowledge_api.primary.get(f"{BASE}/not-a-uuid")

    assert unknown.status_code == 404
    assert malformed.status_code == 422


async def test_web_sources_are_job_scoped_expiring_and_hidden_from_the_api(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    job_id = await knowledge_api.seed_job(knowledge_api.primary_id)
    pages = [
        WebPage(fixture_site.serve(f"/web-{index}", ARTICLE.replace(b"Tides", f"Tides {index}".encode())))
        for index in range(2)
    ]
    missing = WebPage(fixture_site.origin + "/web-missing")

    result = await service_for(knowledge_api).add_web_sources(
        user_id=knowledge_api.primary_id, job_id=job_id, pages=[*pages, missing], allowlist=["127.0.0.1"]
    )

    assert [ref.uri for ref in result.sources] == [page.url for page in pages]
    assert result.failed == 1
    rows = await knowledge_api.rows(
        "SELECT kind, job_id, status, user_id, expires_at > now() + interval '29 days', "
        "expires_at < now() + interval '31 days' FROM rag_sources"
    )
    assert len(rows) == 2
    assert {tuple(row) for row in rows} == {("web", job_id, "ready", knowledge_api.primary_id, True, True)}
    assert await knowledge_api.scalar("SELECT count(*) FROM rag_chunks") > 0
    assert (await knowledge_api.primary.get(BASE)).json()["items"] == []
    for ref in result.sources:
        assert (await knowledge_api.primary.get(f"{BASE}/{ref.source_id}")).status_code == 404
        assert (
            await knowledge_api.primary.delete(f"{BASE}/{ref.source_id}", headers=csrf(knowledge_api.primary))
        ).status_code == 404


async def test_web_sources_reapply_the_domain_lists_and_never_fetch_private_addresses(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    allowed = fixture_site.serve("/allowed", ARTICLE)
    metadata = "http://169.254.169.254/latest/meta-data/"
    outside = "https://outside.example.org/page"
    owner = knowledge_api.primary_id

    listed = await service_for(knowledge_api).add_web_sources(
        user_id=owner,
        job_id=await knowledge_api.seed_job(owner),
        pages=[WebPage(allowed), WebPage(outside), WebPage(metadata)],
        allowlist=["127.0.0.1"],
    )
    blocked = await service_for(knowledge_api).add_web_sources(
        user_id=owner,
        job_id=await knowledge_api.seed_job(owner),
        pages=[WebPage(allowed), WebPage(metadata)],
        blocklist=["127.0.0.1"],
    )

    assert [ref.uri for ref in listed.sources] == [allowed]
    assert listed.skipped == 2
    assert blocked.sources == []
    assert (blocked.skipped, blocked.failed) == (1, 1)
    assert fixture_site.paths().count("/allowed") == 1


async def test_a_job_that_repeats_the_web_step_reuses_its_sources(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    job_id = await knowledge_api.seed_job(knowledge_api.primary_id)
    page = WebPage(fixture_site.serve("/repeat", ARTICLE))
    service = service_for(knowledge_api)

    first = await service.add_web_sources(user_id=knowledge_api.primary_id, job_id=job_id, pages=[page])
    second = await service.add_web_sources(user_id=knowledge_api.primary_id, job_id=job_id, pages=[page])

    assert [ref.source_id for ref in first.sources] == [ref.source_id for ref in second.sources]
    assert fixture_site.paths().count("/repeat") == 1


async def test_the_expiry_task_deletes_expired_web_sources_and_chunks_but_keeps_job_snapshots_and_the_library(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    library = await knowledge_api.ingest_url(fixture_site.serve("/library", ARTICLE))
    job_id = await knowledge_api.seed_job(knowledge_api.primary_id)
    service = service_for(knowledge_api)
    result = await service.add_web_sources(
        user_id=knowledge_api.primary_id,
        job_id=job_id,
        pages=[WebPage(fixture_site.serve("/web", ARTICLE.replace(b"Tides", b"Waves")))],
    )
    [reference] = result.sources
    await knowledge_api.execute(
        "INSERT INTO job_sources (id, job_id, source_id, kind, title, uri, position) "
        "VALUES (gen_random_uuid(), :job, :source, 'web', :title, :uri, 0)",
        job=job_id,
        source=reference.source_id,
        title=reference.title,
        uri=reference.uri,
    )

    assert await service.purge_expired_web_sources() == 0
    resources = knowledge_api.resources
    resources.clock = FrozenClock(resources.clock.now() + timedelta(days=31))
    assert await service_for(knowledge_api).purge_expired_web_sources() == 1

    assert await knowledge_api.scalar("SELECT count(*) FROM rag_sources WHERE kind = 'web'") == 0
    assert (
        await knowledge_api.scalar("SELECT count(*) FROM rag_sources WHERE id = CAST(:id AS uuid)", id=library["id"])
        == 1
    )
    assert (
        await knowledge_api.scalar(
            "SELECT count(*) FROM rag_chunks WHERE source_id = CAST(:id AS uuid)", id=library["id"]
        )
        > 0
    )
    rows = await knowledge_api.rows("SELECT source_id, title, uri FROM job_sources")
    assert [tuple(row) for row in rows] == [(None, reference.title, reference.uri)]


async def test_the_export_contains_source_metadata_and_extracted_text_for_the_owner_only(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    await knowledge_api.ingest_url(fixture_site.serve("/export", ARTICLE))
    await knowledge_api.ingest_upload("notes.md", NOTES, title="My notes")
    await knowledge_api.ingest_upload("theirs.md", NOTES.replace(b"Notes", b"Theirs"), knowledge_api.other)

    async with knowledge_api.database.transaction() as session:
        mine = await export_user_knowledge(session, knowledge_api.primary_id)
        theirs = await export_user_knowledge(session, knowledge_api.other_id)

    sources = exported(mine)
    assert {source["title"] for source in sources} == {"Tides", "My notes"}
    assert all(source["text"] for source in sources)
    assert "storage" not in str(sources).lower()
    assert "asset" not in str(sources).lower()
    assert [source["title"] for source in exported(theirs)] == ["theirs"]


async def test_the_purge_hook_removes_rows_chunks_assets_and_stored_files_of_one_user_only(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    mine_doc = await knowledge_api.ingest_upload("notes.md", NOTES)
    await knowledge_api.ingest_url(fixture_site.serve("/purge", ARTICLE))
    theirs_doc = await knowledge_api.ingest_upload("theirs.md", NOTES.replace(b"Notes", b"Theirs"), knowledge_api.other)
    job_id = await knowledge_api.seed_job(knowledge_api.primary_id)
    await service_for(knowledge_api).add_web_sources(
        user_id=knowledge_api.primary_id,
        job_id=job_id,
        pages=[WebPage(fixture_site.serve("/purge-web", ARTICLE.replace(b"Tides", b"Rivers")))],
    )
    mine_key = knowledge_document_key(knowledge_api.primary_id, UUID(mine_doc["id"]), "md")
    theirs_key = knowledge_document_key(knowledge_api.other_id, UUID(theirs_doc["id"]), "md")
    assert await knowledge_api.media.storage.exists(mine_key)

    async with knowledge_api.database.transaction() as session:
        await purge_user_knowledge(knowledge_api.resources, session, knowledge_api.primary_id)

    assert (
        await knowledge_api.scalar("SELECT count(*) FROM rag_sources WHERE user_id = :u", u=knowledge_api.primary_id)
        == 0
    )
    assert (
        await knowledge_api.scalar("SELECT count(*) FROM rag_chunks WHERE user_id = :u", u=knowledge_api.primary_id)
        == 0
    )
    assert (
        await knowledge_api.scalar(
            "SELECT count(*) FROM assets WHERE owner_user_id = :u AND kind = 'knowledge_document'",
            u=knowledge_api.primary_id,
        )
        == 0
    )
    assert not await knowledge_api.media.storage.exists(mine_key)
    assert await knowledge_api.media.storage.exists(theirs_key)
    assert (
        await knowledge_api.scalar("SELECT count(*) FROM rag_sources WHERE user_id = :u", u=knowledge_api.other_id) == 1
    )
    assert user_knowledge_prefix(knowledge_api.primary_id).startswith("knowledge/u/")


async def test_the_domain_rate_limit_is_shared_across_callers_through_redis(knowledge_api: KnowledgeApi) -> None:
    limiter = knowledge_api.resources.rate_limiter
    limiter.enabled = True
    domain_limiter = RedisDomainLimiter(limiter)

    await domain_limiter.acquire("busy.example.org", per_minute=2, patience=0)
    await domain_limiter.acquire("busy.example.org", per_minute=2, patience=0)
    with pytest.raises(IngestFailure) as raised:
        await domain_limiter.acquire("busy.example.org", per_minute=2, patience=0)
    await domain_limiter.acquire("quiet.example.org", per_minute=2, patience=0)

    assert raised.value.code == FailureCode.DOMAIN_BUSY


async def test_a_busy_domain_fails_the_ingestion_with_a_retryable_message(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    await knowledge_api.set_runtime("knowledge.domain_rate_limit_per_minute", 1)
    knowledge_api.resources.rate_limiter.enabled = True
    for index in range(2):
        fixture_site.serve(f"/rate-{index}", ARTICLE.replace(b"Tides", f"Rate {index}".encode()))
    first = await knowledge_api.add_url(fixture_site.origin + "/rate-0")
    second = await knowledge_api.add_url(fixture_site.origin + "/rate-1")

    runner = ingestion_runner_for(knowledge_api.resources)
    knowledge_api.enqueued.clear()
    await runner.run(UUID(first.json()["id"]), patience=0)
    await runner.run(UUID(second.json()["id"]), patience=0)

    assert (await knowledge_api.get(first.json()["id"]))["status"] == "ready"
    busy = await knowledge_api.get(second.json()["id"])
    assert (busy["status"], busy["errorCode"]) == ("failed", "domain_busy")
    assert "minute" in busy["error"]
