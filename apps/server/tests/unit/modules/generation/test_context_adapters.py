from collections.abc import AsyncGenerator, Collection, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.generation import FakeSettingsReader
from tests.fakes.pipeline import make_job
from tests.fakes.references import memory_item

from motionile.core.ids import new_id
from motionile.engine.ai.job_options import JobOptions
from motionile.engine.ai.llm.models import CallContext
from motionile.engine.ai.memory import RecalledMemories
from motionile.engine.ai.ports import SkillLayer, SkillSummary, SkillUse, SourceUse
from motionile.engine.ai.references import WebSearchContextProvider
from motionile.engine.ai.search import FakeSearchProvider, SearchRateLimited, SearchResult, SearchUnavailable
from motionile.engine.ai.skills.ports import PinnedSkill
from motionile.modules.credits import UsageEntry
from motionile.modules.generation.context_recorder import SqlJobContextRecorder
from motionile.modules.generation.context_repository import SourceScope, WebSourceRow
from motionile.modules.generation.knowledge_retriever import KnowledgeRetrieverAdapter
from motionile.modules.generation.memory_recall import MemoryRecallAdapter
from motionile.modules.generation.runtime_settings import RuntimeSettings
from motionile.modules.generation.skill_ports import PinnedSkillResolver
from motionile.modules.generation.web_gateway import (
    ESTIMATED_COST_MICROS_USD,
    EXA_ESTIMATED_COST_MICROS_USD,
    FAKE_COST_MICROS_USD,
    TAVILY_ESTIMATED_COST_MICROS_USD,
    PaidSearchWithoutSourcesError,
    WebSearchAdapter,
    WebSearchDeps,
)
from motionile.modules.knowledge import RetrievedPassage as LibraryPassage
from motionile.modules.knowledge import WebIngestResult, WebPage, WebSourceRef
from motionile.modules.skills import PinFailure, PinFailureCode, PinValidation, ResolvedPin, UserSkillCandidate


@asynccontextmanager
async def transaction() -> AsyncGenerator[AsyncSession]:
    yield AsyncSession()


class RecordingTracer:
    def __init__(self) -> None:
        self.spans: list[str] = []
        self.failures: list[str] = []

    def span(self, context: CallContext, name: str, summary: str) -> "RecordingSpan":
        del context, summary
        self.spans.append(name)
        return RecordingSpan(self)


class RecordingSpan:
    def __init__(self, tracer: RecordingTracer) -> None:
        self._tracer = tracer

    def set_output(self, summary: str) -> None:
        del summary

    def set_usage(self, usage: object) -> None:
        del usage

    def fail(self, code: str) -> None:
        self._tracer.failures.append(code)

    def end(self) -> None:
        return None


@dataclass
class WebStore:
    ready: list[WebSourceRow] = field(default_factory=list[WebSourceRow])
    paid: int = 0
    scopes: dict[UUID, SourceScope] = field(default_factory=dict[UUID, SourceScope])

    def factory(self, session: AsyncSession) -> "WebStore":
        del session
        return self

    async def ready_web_sources(self, user_id: UUID, job_id: UUID) -> list[WebSourceRow]:
        del user_id, job_id
        return list(self.ready)

    async def searches_paid(self, job_id: UUID) -> int:
        del job_id
        return self.paid

    async def source_scopes(self, user_id: UUID, source_ids: Collection[UUID]) -> dict[UUID, SourceScope]:
        del user_id
        return {source_id: self.scopes[source_id] for source_id in source_ids if source_id in self.scopes}


class RecordingPages:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.skipped = 0
        self.failure: Exception | None = None

    async def add_web_sources(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        pages: Sequence[WebPage],
        blocklist: Iterable[str] = (),
        allowlist: Iterable[str] = (),
    ) -> WebIngestResult:
        self.calls.append(
            {
                "user_id": user_id,
                "job_id": job_id,
                "urls": [page.url for page in pages],
                "blocklist": tuple(blocklist),
                "allowlist": tuple(allowlist),
            }
        )
        if self.failure is not None:
            raise self.failure
        refs = [WebSourceRef(new_id(), page.title or page.url, page.url) for page in pages]
        return WebIngestResult(refs, self.skipped, 0)


class ScriptedProvider:
    name = "scripted"

    def __init__(self, *steps: Exception | list[SearchResult]) -> None:
        self.steps = list(steps)
        self.calls = 0
        self.last: dict[str, Any] = {}

    async def search(
        self,
        query: str,
        *,
        max_results: int,
        safe_search: bool = True,
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
    ) -> list[SearchResult]:
        self.calls += 1
        self.last = {
            "query": query,
            "max_results": max_results,
            "safe_search": safe_search,
            "include": tuple(include_domains),
            "exclude": tuple(exclude_domains),
        }
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def result(url: str, title: str = "Page") -> SearchResult:
    return SearchResult(title=title, url=url, snippet="text")


class SearchHarness:
    def __init__(self, provider: ScriptedProvider | FakeSearchProvider, **settings: Any) -> None:
        self.provider = provider
        self.store = WebStore()
        self.pages = RecordingPages()
        self.tracer = RecordingTracer()
        self.usage: list[UsageEntry] = []
        self.sleeps: list[float] = []
        self.reader = FakeSettingsReader(**settings)
        self.adapter = WebSearchAdapter(
            WebSearchDeps(
                provider=provider,
                pages=self.pages,
                runtime=RuntimeSettings(self.reader),
                transaction=transaction,
                tracer=self.tracer,
                store_factory=self.store.factory,
                usage=self.record_usage,
                sleep=self.sleep,
            )
        )

    async def record_usage(self, session: AsyncSession, entry: UsageEntry) -> UUID:
        del session
        self.usage.append(entry)
        return new_id()

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)


async def test_a_search_goes_through_the_provider_with_safe_search_and_ingests_the_results() -> None:
    provider = ScriptedProvider([result("https://a.example/one", "One"), result("https://b.example/two", "Two")])
    harness = SearchHarness(provider)
    job = make_job(query="latest python release")

    found = await harness.adapter.search_and_ingest(job, query="latest python release", topic=None)

    assert [page.uri for page in found.sources] == ["https://a.example/one", "https://b.example/two"]
    assert provider.last["safe_search"] is True
    assert provider.last["max_results"] == 5
    assert provider.last["query"] == "latest python release"
    assert harness.pages.calls[0]["urls"] == ["https://a.example/one", "https://b.example/two"]
    assert harness.pages.calls[0]["user_id"] == job.user_id
    assert harness.pages.calls[0]["job_id"] == job.id


async def test_every_provider_call_writes_one_usage_row_and_a_trace_span() -> None:
    harness = SearchHarness(ScriptedProvider([result("https://a.example/one")]))
    job = make_job()

    await harness.adapter.search_and_ingest(job, query="python", topic=None)

    assert len(harness.usage) == 1
    entry = harness.usage[0]
    assert (entry.stage, entry.provider, entry.job_id, entry.user_id) == ("search", "scripted", job.id, job.user_id)
    assert entry.key == f"search:{job.id}:1"
    assert harness.tracer.spans == ["search.scripted"]


async def test_the_topic_joins_the_query_when_it_is_not_in_it() -> None:
    provider = ScriptedProvider([result("https://a.example/one")])
    harness = SearchHarness(provider)

    await harness.adapter.search_and_ingest(make_job(), query="how is it priced", topic="Cloud storage")

    assert provider.last["query"] == "Cloud storage how is it priced"


async def test_a_job_that_already_owns_web_sources_is_not_searched_again() -> None:
    provider = ScriptedProvider()
    harness = SearchHarness(provider)
    existing = WebSourceRow(new_id(), "Earlier", "https://a.example/one")
    harness.store.ready = [existing]

    found = await harness.adapter.search_and_ingest(make_job(), query="python", topic=None)

    assert [(page.source_id, page.title, page.uri) for page in found.sources] == [
        (existing.id, "Earlier", "https://a.example/one")
    ]
    assert provider.calls == 0
    assert harness.usage == []


async def test_a_retry_after_a_paid_search_that_left_no_source_does_not_pay_twice_and_fails() -> None:
    provider = ScriptedProvider()
    harness = SearchHarness(provider)
    harness.store.paid = 1

    with pytest.raises(PaidSearchWithoutSourcesError):
        await harness.adapter.search_and_ingest(make_job(), query="python", topic=None)

    assert provider.calls == 0
    assert harness.pages.calls == []
    assert harness.usage == []


async def test_a_retry_after_a_paid_search_returns_the_sources_that_were_ingested() -> None:
    provider = ScriptedProvider()
    harness = SearchHarness(provider)
    harness.store.paid = 1
    existing = WebSourceRow(new_id(), "Earlier", "https://a.example/one")
    harness.store.ready = [existing]

    found = await harness.adapter.search_and_ingest(make_job(), query="python", topic=None)

    assert [page.source_id for page in found.sources] == [existing.id]
    assert provider.calls == 0
    assert harness.usage == []


async def test_a_paid_search_whose_retry_found_no_source_is_reported_as_a_failed_search_not_a_search() -> None:
    provider = ScriptedProvider()
    harness = SearchHarness(provider)
    harness.store.paid = 1
    web = WebSearchContextProvider(harness.adapter, today=lambda: date(2026, 11, 1))
    job = make_job(
        query="latest python release",
        options=JobOptions.model_validate(
            {
                "durationSeconds": 60,
                "aspects": ["16:9"],
                "style": "minimal-dark",
                "voiceId": str(uuid4()),
                "language": "en",
                "webSearch": "on",
            }
        ),
    )

    section = await web.gather(job)

    assert section is not None
    assert section.contribution is not None
    assert section.contribution.web_decision == "search_failed"
    assert section.contribution.web_searched is False
    assert section.contribution.sources == ()
    assert provider.calls == 0


async def test_a_first_search_whose_ingestion_fails_is_still_recorded_as_spend() -> None:
    provider = ScriptedProvider([result("https://a.example/one")])
    harness = SearchHarness(provider)
    harness.pages.failure = RuntimeError("storage unavailable")
    job = make_job()

    with pytest.raises(RuntimeError, match="storage unavailable"):
        await harness.adapter.search_and_ingest(job, query="python", topic=None)

    assert [(entry.stage, entry.job_id, entry.key) for entry in harness.usage] == [
        ("search", job.id, f"search:{job.id}:1")
    ]


async def test_the_search_provider_costs_are_named_estimates() -> None:
    assert (TAVILY_ESTIMATED_COST_MICROS_USD, EXA_ESTIMATED_COST_MICROS_USD, FAKE_COST_MICROS_USD) == (
        8_000,
        7_000,
        0,
    )
    assert ESTIMATED_COST_MICROS_USD == {
        "tavily": TAVILY_ESTIMATED_COST_MICROS_USD,
        "exa": EXA_ESTIMATED_COST_MICROS_USD,
        "fake": FAKE_COST_MICROS_USD,
    }


async def test_blocked_and_unlisted_domains_are_filtered_from_the_results() -> None:
    provider = ScriptedProvider(
        [result("https://good.example/a"), result("https://sub.bad.example/b"), result("https://good.example/c")]
    )
    harness = SearchHarness(provider, **{"search.domain_blocklist": ["Bad.Example"]})

    found = await harness.adapter.search_and_ingest(make_job(), query="python", topic=None)

    assert [page.uri for page in found.sources] == ["https://good.example/a", "https://good.example/c"]
    assert provider.last["exclude"] == ("bad.example",)
    assert harness.pages.calls[0]["blocklist"] == ("bad.example",)


async def test_an_allowlist_keeps_only_listed_domains_and_is_passed_to_the_ingestion() -> None:
    provider = ScriptedProvider([result("https://docs.example/a"), result("https://other.example/b")])
    harness = SearchHarness(provider, **{"search.domain_allowlist": ["docs.example"]})

    found = await harness.adapter.search_and_ingest(make_job(), query="python", topic=None)

    assert [page.uri for page in found.sources] == ["https://docs.example/a"]
    assert provider.last["include"] == ("docs.example",)
    assert harness.pages.calls[0]["allowlist"] == ("docs.example",)
    assert found.skipped == 1


async def test_the_result_count_follows_the_setting_and_is_capped() -> None:
    capped = ScriptedProvider([])
    wide = SearchHarness(capped, **{"search.max_results": 50})
    await wide.adapter.search_and_ingest(make_job(), query="x", topic=None)
    small = ScriptedProvider([])
    await SearchHarness(small, **{"search.max_results": 2}).adapter.search_and_ingest(make_job(), query="x", topic=None)

    assert (capped.last["max_results"], small.last["max_results"]) == (20, 2)


async def test_a_rate_limited_call_waits_the_advised_time_and_retries() -> None:
    provider = ScriptedProvider(
        SearchRateLimited("rate_limited", retry_after_seconds=3.5), [result("https://a.example/x")]
    )
    harness = SearchHarness(provider)

    found = await harness.adapter.search_and_ingest(make_job(), query="python", topic=None)

    assert len(found.sources) == 1
    assert harness.sleeps == [3.5]
    assert provider.calls == 2
    assert len(harness.usage) == 1
    assert harness.tracer.failures == ["search_rate_limited"]


async def test_a_long_retry_after_is_capped() -> None:
    provider = ScriptedProvider(SearchRateLimited("rate_limited", retry_after_seconds=3_600), [])
    harness = SearchHarness(provider)

    await harness.adapter.search_and_ingest(make_job(), query="python", topic=None)

    assert harness.sleeps == [20.0]


async def test_retries_are_bounded_and_the_last_error_surfaces() -> None:
    provider = ScriptedProvider(*[SearchRateLimited("rate_limited") for _ in range(5)])
    harness = SearchHarness(provider)

    with pytest.raises(SearchRateLimited):
        await harness.adapter.search_and_ingest(make_job(), query="python", topic=None)

    assert provider.calls == 3
    assert harness.usage == []


async def test_a_transient_failure_is_retried_and_a_permanent_one_is_not() -> None:
    transient = ScriptedProvider(SearchUnavailable("timeout"), [result("https://a.example/x")])
    harness = SearchHarness(transient)
    found = await harness.adapter.search_and_ingest(make_job(), query="python", topic=None)
    permanent = ScriptedProvider(SearchUnavailable("unauthorized"), [result("https://a.example/x")])

    with pytest.raises(SearchUnavailable):
        await SearchHarness(permanent).adapter.search_and_ingest(make_job(), query="python", topic=None)

    assert len(found.sources) == 1
    assert permanent.calls == 1


async def test_results_that_are_all_filtered_ingest_nothing() -> None:
    provider = ScriptedProvider([result("https://bad.example/a")])
    harness = SearchHarness(provider, **{"search.domain_blocklist": ["bad.example"]})

    found = await harness.adapter.search_and_ingest(make_job(), query="python", topic=None)

    assert (found.sources, found.skipped) == ((), 1)
    assert harness.pages.calls == []
    assert len(harness.usage) == 1


async def test_the_fake_provider_runs_without_a_network() -> None:
    provider = FakeSearchProvider({}, fallback=lambda _query: [result("https://fixture.example/page", "Fixture")])
    harness = SearchHarness(provider)

    found = await harness.adapter.search_and_ingest(make_job(), query="anything", topic=None)

    assert [page.title for page in found.sources] == ["Fixture"]
    assert (harness.usage[0].provider, harness.usage[0].cost_micros_usd) == ("fake", 0)


class RecordingRecaller:
    def __init__(self, memories: RecalledMemories) -> None:
        self.memories = memories
        self.calls: list[dict[str, Any]] = []
        self.lookups: list[dict[str, Any]] = []

    async def recall(  # noqa: PLR0913
        self,
        session: AsyncSession,
        user_id: UUID,
        query: str,
        *,
        topic: str | None = None,
        token_budget: int | None = None,
        limit: int | None = None,
        job_id: UUID | None = None,
    ) -> RecalledMemories:
        del session
        self.calls.append(
            {"user": user_id, "query": query, "topic": topic, "budget": token_budget, "limit": limit, "job": job_id}
        )
        return self.memories

    async def recall_by_ids(
        self, session: AsyncSession, user_id: UUID, memory_ids: Sequence[UUID], *, token_budget: int | None = None
    ) -> RecalledMemories:
        del session
        self.lookups.append({"user": user_id, "ids": list(memory_ids), "budget": token_budget})
        return self.memories


async def test_memory_recall_runs_for_the_jobs_owner_inside_its_own_transaction() -> None:
    recalled = RecalledMemories.of([memory_item("Prefers short videos")])
    recaller = RecordingRecaller(recalled)
    job = make_job()

    found = await MemoryRecallAdapter(transaction, recaller).recall(
        job, query="dns", topic="Networking", token_budget=300, limit=4
    )

    assert found is recalled
    assert recaller.calls == [
        {"user": job.user_id, "query": "dns", "topic": "Networking", "budget": 300, "limit": 4, "job": job.id}
    ]


async def test_a_lookup_by_ids_runs_for_the_jobs_owner_and_passes_the_ids_in_order() -> None:
    recalled = RecalledMemories.of([memory_item("Prefers short videos")])
    recaller = RecordingRecaller(recalled)
    job = make_job()
    wanted = [new_id(), new_id()]

    found = await MemoryRecallAdapter(transaction, recaller).by_ids(job, wanted)

    assert found is recalled
    assert recaller.lookups == [{"user": job.user_id, "ids": wanted, "budget": None}]
    assert recaller.calls == []


async def test_a_lookup_of_no_ids_does_not_open_a_transaction() -> None:
    recaller = RecordingRecaller(RecalledMemories.of([memory_item("Prefers short videos")]))

    found = await MemoryRecallAdapter(transaction, recaller).by_ids(make_job(), [])

    assert found.items == ()
    assert recaller.lookups == []


def library_passage(source_id: UUID, text: str = "Resolvers cache answers.") -> LibraryPassage:
    return LibraryPassage(
        chunk_id=new_id(),
        source_id=source_id,
        source_title="Guide",
        source_uri=None,
        heading="Caching",
        text=text,
        token_count=12,
        flagged=False,
    )


class FakeLibrary:
    def __init__(self, passages: list[LibraryPassage]) -> None:
        self.passages = passages
        self.retrievals: list[dict[str, Any]] = []
        self.lookups: list[dict[str, Any]] = []

    async def retrieve(  # noqa: PLR0913
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        source_ids: Collection[UUID],
        job_id: UUID | None,
        query_text: str,
        query_embedding: Sequence[float],
        token_budget: int,
        top_k: int,
        rerank: object = None,
    ) -> list[LibraryPassage]:
        del session
        self.retrievals.append(
            {
                "user": user_id,
                "sources": list(source_ids),
                "job": job_id,
                "query": query_text,
                "dimensions": len(query_embedding),
                "budget": token_budget,
                "top_k": top_k,
                "rerank": rerank,
            }
        )
        return list(self.passages)

    async def chunks_by_ids(
        self, session: AsyncSession, *, user_id: UUID, chunk_ids: Collection[UUID]
    ) -> dict[UUID, LibraryPassage]:
        del session
        self.lookups.append({"user": user_id, "chunks": list(chunk_ids)})
        return {item.chunk_id: item for item in self.passages if item.chunk_id in chunk_ids}


def job_with_sources(*source_ids: UUID) -> Any:
    options = JobOptions.model_validate(
        {
            "durationSeconds": 60,
            "aspects": ["16:9"],
            "style": "minimal-dark",
            "voiceId": str(uuid4()),
            "language": "en",
            "sourceIds": [str(source_id) for source_id in source_ids],
        }
    )
    return make_job(options=options)


async def test_retrieval_is_scoped_to_the_owner_the_attached_sources_and_the_job() -> None:
    attached, web = new_id(), new_id()
    job = job_with_sources(attached)
    library = FakeLibrary([library_passage(attached), library_passage(web)])
    store = WebStore(scopes={attached: SourceScope("document", None), web: SourceScope("web", job.id)})
    adapter = KnowledgeRetrieverAdapter(transaction, library, store.factory)

    found = await adapter.retrieve(job, query="dns", embedding=[0.1, 0.2], token_budget=900, top_k=4, rerank=False)

    assert library.retrievals == [
        {
            "user": job.user_id,
            "sources": [attached],
            "job": job.id,
            "query": "dns",
            "dimensions": 2,
            "budget": 900,
            "top_k": 4,
            "rerank": None,
        }
    ]
    assert [(item.source_id, item.source_kind) for item in found.items] == [(attached, "document"), (web, "web")]


async def test_passages_from_other_scopes_never_leave_the_adapter() -> None:
    attached, unattached, other_jobs_web = new_id(), new_id(), new_id()
    job = job_with_sources(attached)
    library = FakeLibrary([library_passage(attached), library_passage(unattached), library_passage(other_jobs_web)])
    store = WebStore(
        scopes={
            attached: SourceScope("url", None),
            unattached: SourceScope("document", None),
            other_jobs_web: SourceScope("web", new_id()),
        }
    )
    adapter = KnowledgeRetrieverAdapter(transaction, library, store.factory)

    retrieved = await adapter.retrieve(job, query="dns", embedding=[0.1], token_budget=900, top_k=4, rerank=False)
    by_id = await adapter.passages_by_ids(job, [item.chunk_id for item in library.passages])

    assert [item.source_id for item in retrieved.items] == [attached]
    assert [item.source_id for item in by_id.items] == [attached]


async def test_passages_by_ids_keep_the_requested_order_and_skip_missing_chunks() -> None:
    attached = new_id()
    job = job_with_sources(attached)
    first, second = library_passage(attached, "first"), library_passage(attached, "second")
    library = FakeLibrary([first, second])
    store = WebStore(scopes={attached: SourceScope("document", None)})
    adapter = KnowledgeRetrieverAdapter(transaction, library, store.factory)

    found = await adapter.passages_by_ids(job, [second.chunk_id, new_id(), first.chunk_id])

    assert [item.text for item in found.items] == ["second", "first"]
    assert library.lookups[0]["user"] == job.user_id


async def test_looking_up_no_chunks_does_not_touch_the_database() -> None:
    library = FakeLibrary([])
    adapter = KnowledgeRetrieverAdapter(transaction, library, WebStore().factory)

    assert (await adapter.passages_by_ids(make_job(), [])).items == ()
    assert library.lookups == []


@dataclass
class RecordingWriter:
    calls: list[tuple[UUID, list[UUID], list[SourceUse], list[SkillUse]]] = field(
        default_factory=list[tuple[UUID, list[UUID], list[SourceUse], list[SkillUse]]]
    )
    known: bool = True

    def factory(self, session: AsyncSession) -> "RecordingWriter":
        del session
        return self

    async def replace(
        self, job_id: UUID, memories: Sequence[UUID], sources: Sequence[SourceUse], skills: Sequence[SkillUse]
    ) -> bool:
        self.calls.append((job_id, list(memories), list(sources), list(skills)))
        return self.known


async def test_the_recorder_replaces_the_context_of_the_job_in_one_transaction() -> None:
    writer = RecordingWriter()
    job_id, memory_id = new_id(), new_id()
    source = SourceUse(new_id(), "web", "A page", "https://a.example", 0)
    skill = SkillUse(new_id(), new_id(), "my-diagrams", pinned=True, user=True)

    await SqlJobContextRecorder(transaction, writer.factory).record(
        job_id, memories=[memory_id], sources=[source], skills=[skill]
    )
    await SqlJobContextRecorder(transaction, writer.factory).record(job_id, memories=[], sources=[], skills=[])

    assert writer.calls == [(job_id, [memory_id], [source], [skill]), (job_id, [], [], [])]


async def test_recording_for_a_job_that_is_gone_is_skipped_quietly() -> None:
    writer = RecordingWriter(known=False)

    await SqlJobContextRecorder(transaction, writer.factory).record(new_id(), memories=[], sources=[], skills=[])

    assert len(writer.calls) == 1


def summary(slug: str, version_id: UUID, layer: SkillLayer = SkillLayer.VISUAL) -> SkillSummary:
    return SkillSummary(slug=slug, name=slug.title(), description="d", layer=layer, version_id=version_id)


class StubUsers:
    def __init__(self, candidates: list[UserSkillCandidate]) -> None:
        self.candidates = candidates
        self.asked: list[tuple[UUID, list[UUID]]] = []

    async def by_ids(self, user_id: UUID, ids: Sequence[UUID]) -> list[UserSkillCandidate]:
        self.asked.append((user_id, list(ids)))
        return [item for item in self.candidates if item.skill_id in ids]


class StubSystem:
    def __init__(self, summaries: list[SkillSummary]) -> None:
        self.summaries = summaries

    async def by_slugs(self, slugs: Sequence[str]) -> list[SkillSummary]:
        return [item for item in self.summaries if item.slug in slugs]


def validator_for(pins: dict[UUID, ResolvedPin]) -> Any:
    async def validate(session: AsyncSession, user_id: UUID, ids: Sequence[UUID], budget: int) -> PinValidation:
        del session, user_id, budget
        (skill_id,) = ids
        pin = pins.get(skill_id)
        if pin is None:
            return PinValidation((), PinFailure(PinFailureCode.NOT_FOUND, skill_id))
        return PinValidation((pin,), None, pin.token_count)

    return validate


async def test_pins_resolve_for_user_and_system_skills_and_omit_unusable_ones() -> None:
    owner = new_id()
    mine, builtin, gone = new_id(), new_id(), new_id()
    mine_version, builtin_version = new_id(), new_id()
    pins = {
        mine: ResolvedPin(mine, mine_version, "my-diagrams", SkillLayer.VISUAL, 80, is_user=True),
        builtin: ResolvedPin(builtin, builtin_version, "flow", SkillLayer.VISUAL, 60, is_user=False),
    }
    users = StubUsers([UserSkillCandidate(mine, summary("my-diagrams", mine_version))])
    system = StubSystem([summary("flow", builtin_version)])
    resolver = PinnedSkillResolver(transaction, users, system, validator_for(pins))

    found = await resolver.resolve(owner, [mine, gone, builtin])

    assert [(item.skill_id, item.is_user, item.summary.slug) for item in found] == [
        (mine, True, "my-diagrams"),
        (builtin, False, "flow"),
    ]
    assert all(item.summary.skill_id == item.skill_id for item in found)
    assert users.asked == [(owner, [mine])]


async def test_a_pin_whose_version_changed_since_validation_is_omitted() -> None:
    mine = new_id()
    pins = {mine: ResolvedPin(mine, new_id(), "my-diagrams", SkillLayer.VISUAL, 80, is_user=True)}
    users = StubUsers([UserSkillCandidate(mine, summary("my-diagrams", new_id()))])
    resolver = PinnedSkillResolver(transaction, users, StubSystem([]), validator_for(pins))

    assert list[PinnedSkill](await resolver.resolve(new_id(), [mine])) == []


async def test_a_system_pin_without_a_current_summary_is_omitted() -> None:
    builtin = new_id()
    pins = {builtin: ResolvedPin(builtin, new_id(), "flow", SkillLayer.VISUAL, 60, is_user=False)}
    resolver = PinnedSkillResolver(transaction, StubUsers([]), StubSystem([]), validator_for(pins))

    assert list[PinnedSkill](await resolver.resolve(new_id(), [builtin])) == []
