import asyncio
from collections.abc import Sequence
from uuid import UUID

from tests.integration.knowledge.fixture_server import FixtureSite
from tests.integration.knowledge.support import KnowledgeApi
from tests.unit.engine.ai.rag.documents import LONG_PARAGRAPH, html_page

from motionile.engine.ai.llm.models import CallContext, Embedder
from motionile.modules.knowledge.factory import embedder_for, page_fetcher_for, tracer_for
from motionile.modules.knowledge.ingest import IngestionRunner
from motionile.modules.knowledge.repository import SqlKnowledgeRepository
from motionile.modules.knowledge.runtime import PlatformRuntimeSettings
from motionile.modules.knowledge.screening import SafetyKnowledgeScreening, sandboxed_extractor
from motionile.modules.media import assets_for

SECTIONS = 600


def article(label: str) -> bytes:
    sections = "".join(f"<h2>{label} part {index}</h2><p>{LONG_PARAGRAPH} {label}</p>" for index in range(SECTIONS))
    return html_page(f"<main><h1>{label}</h1>{sections}</main>", title=label)


class BarrierEmbedder:
    def __init__(self, inner: Embedder, parties: int) -> None:
        self._inner = inner
        self._barrier = asyncio.Barrier(parties)
        self.model = inner.model
        self.dimensions = inner.dimensions

    async def embed(self, texts: Sequence[str], context: CallContext) -> list[list[float]]:
        vectors = await self._inner.embed(texts, context)
        await self._barrier.wait()
        return vectors


def runner_with(api: KnowledgeApi, embedder: Embedder) -> IngestionRunner:
    resources = api.resources
    return IngestionRunner(
        transaction=resources.database.transaction,
        store_factory=SqlKnowledgeRepository,
        assets=assets_for(resources),
        fetcher=page_fetcher_for(resources),
        embedder=embedder,
        tracer=tracer_for(resources),
        runtime=PlatformRuntimeSettings(resources.redis_store),
        clock=resources.clock,
        screening=SafetyKnowledgeScreening(resources),
        extract=sandboxed_extractor(resources.settings),
    )


async def test_two_ingestions_that_each_fit_but_not_together_cannot_both_store_their_chunks(
    knowledge_api: KnowledgeApi, fixture_site: FixtureSite
) -> None:
    probe = await knowledge_api.ingest_url(fixture_site.serve("/probe", article("Probe")))
    single = probe["chunkCount"]
    assert single > 1
    await knowledge_api.execute("DELETE FROM rag_sources")
    limit = single + single // 2
    await knowledge_api.set_runtime("knowledge.max_chunks_per_user", limit)
    first = await knowledge_api.add_url(fixture_site.serve("/first", article("First")))
    second = await knowledge_api.add_url(fixture_site.serve("/second", article("Second")))
    knowledge_api.enqueued.clear()
    runner = runner_with(knowledge_api, BarrierEmbedder(embedder_for(knowledge_api.resources), parties=2))

    await asyncio.gather(runner.run(UUID(first.json()["id"])), runner.run(UUID(second.json()["id"])))

    statuses = sorted(
        (row[0], row[1]) for row in await knowledge_api.rows("SELECT status, coalesce(error_code, '') FROM rag_sources")
    )
    assert statuses == [("failed", "chunk_limit"), ("ready", "")]
    stored = await knowledge_api.scalar("SELECT count(*) FROM rag_chunks")
    assert stored <= limit
    assert stored == await knowledge_api.scalar("SELECT coalesce(sum(chunk_count), 0) FROM rag_sources")
