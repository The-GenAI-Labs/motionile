import asyncio
from collections.abc import Awaitable, Callable, Iterable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Final, Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.llm.models import CallContext, Tracer
from motionile.engine.ai.ports import JobSnapshot
from motionile.engine.ai.references.ports import WebIngestResult, WebPageSource
from motionile.engine.ai.search import (
    SearchProvider,
    SearchRateLimited,
    SearchResult,
    SearchUnavailable,
    filter_results,
    normalize_domains,
)
from motionile.modules.credits import UsageEntry, record_usage
from motionile.modules.generation.context_repository import SEARCH_STAGE, SqlWebSearchRepository, WebSearchStore
from motionile.modules.generation.runtime_settings import RuntimeSettings
from motionile.modules.knowledge import WebIngestResult as IngestedPages
from motionile.modules.knowledge import WebPage

logger = structlog.get_logger(__name__)

MAX_ATTEMPTS: Final = 3
MAX_RETRY_WAIT_SECONDS: Final = 20.0
DEFAULT_RETRY_WAIT_SECONDS: Final = 1.0
MAX_PROVIDER_RESULTS: Final = 20
MAX_QUERY_CHARACTERS: Final = 400
TRANSIENT_REASONS: Final = frozenset({"timeout", "server_error", "unreachable"})
TAVILY_ESTIMATED_COST_MICROS_USD: Final = 8_000
EXA_ESTIMATED_COST_MICROS_USD: Final = 7_000
FAKE_COST_MICROS_USD: Final = 0
ESTIMATED_COST_MICROS_USD: Final[dict[str, int]] = {
    "tavily": TAVILY_ESTIMATED_COST_MICROS_USD,
    "exa": EXA_ESTIMATED_COST_MICROS_USD,
    "fake": FAKE_COST_MICROS_USD,
}

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type Sleep = Callable[[float], Awaitable[None]]
type UsageRecorder = Callable[[AsyncSession, UsageEntry], Awaitable[UUID]]
type StoreFactory = Callable[[AsyncSession], WebSearchStore]


class WebPageIngestion(Protocol):
    async def add_web_sources(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        pages: Sequence[WebPage],
        blocklist: Iterable[str] = (),
        allowlist: Iterable[str] = (),
    ) -> IngestedPages: ...


@dataclass(frozen=True, slots=True)
class WebSearchDeps:
    provider: SearchProvider
    pages: WebPageIngestion
    runtime: RuntimeSettings
    transaction: Transaction
    tracer: Tracer
    store_factory: StoreFactory = SqlWebSearchRepository
    usage: UsageRecorder = record_usage
    sleep: Sleep = asyncio.sleep


@dataclass(frozen=True, slots=True)
class SearchLimits:
    max_results: int
    blocklist: tuple[str, ...]
    allowlist: tuple[str, ...]


def search_text(query: str, topic: str | None) -> str:
    cleaned = " ".join(query.split())
    if topic and topic.casefold() not in cleaned.casefold():
        cleaned = f"{topic} {cleaned}"
    return cleaned[:MAX_QUERY_CHARACTERS]


def retry_wait(error: SearchRateLimited) -> float:
    wait = error.retry_after_seconds if error.retry_after_seconds is not None else DEFAULT_RETRY_WAIT_SECONDS
    return min(max(wait, 0.0), MAX_RETRY_WAIT_SECONDS)


def pages_of(results: Sequence[SearchResult]) -> list[WebPage]:
    return [WebPage(result.url, result.title) for result in results]


class PaidSearchWithoutSourcesError(Exception):
    def __init__(self) -> None:
        super().__init__("a paid web search left no usable source and is not repeated")


class WebSearchAdapter:
    def __init__(self, deps: WebSearchDeps) -> None:
        self._deps = deps

    async def search_and_ingest(self, job: JobSnapshot, *, query: str, topic: str | None) -> WebIngestResult:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            ready = await store.ready_web_sources(job.user_id, job.id)
            paid = await store.searches_paid(job.id)
            limits = await self._limits(session)
        if ready:
            return WebIngestResult(sources=tuple(WebPageSource(row.id, row.title, row.uri) for row in ready))
        if paid > 0:
            logger.info("generation.web_search_already_paid", job_id=str(job.id))
            raise PaidSearchWithoutSourcesError
        results = await self._search(job, search_text(query, topic), limits)
        kept = filter_results(results, limits.blocklist, limits.allowlist)[: limits.max_results]
        if not kept:
            return WebIngestResult(skipped=len(results))
        ingested = await self._deps.pages.add_web_sources(
            user_id=job.user_id,
            job_id=job.id,
            pages=pages_of(kept),
            blocklist=limits.blocklist,
            allowlist=limits.allowlist,
        )
        return WebIngestResult(
            sources=tuple(WebPageSource(ref.source_id, ref.title, ref.uri) for ref in ingested.sources),
            skipped=ingested.skipped + len(results) - len(kept),
            failed=ingested.failed,
        )

    async def _limits(self, session: AsyncSession) -> SearchLimits:
        runtime = self._deps.runtime
        maximum = await runtime.integer(session, "search.max_results")
        blocklist = await runtime.strings(session, "search.domain_blocklist")
        allowlist = await runtime.strings(session, "search.domain_allowlist")
        return SearchLimits(
            max_results=max(1, min(maximum, MAX_PROVIDER_RESULTS)),
            blocklist=tuple(sorted(normalize_domains(blocklist))),
            allowlist=tuple(sorted(normalize_domains(allowlist))),
        )

    async def _search(self, job: JobSnapshot, text: str, limits: SearchLimits) -> list[SearchResult]:
        provider = self._deps.provider
        last: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            context = CallContext(job.user_id, job.id, SEARCH_STAGE, f"search:{job.id}:{attempt}")
            span = self._deps.tracer.span(context, f"search.{provider.name}", f"web search attempt {attempt}")
            try:
                results = await provider.search(
                    text,
                    max_results=limits.max_results,
                    safe_search=True,
                    include_domains=limits.allowlist,
                    exclude_domains=limits.blocklist,
                )
            except SearchRateLimited as error:
                span.fail(error.code)
                span.end()
                last = error
                if attempt < MAX_ATTEMPTS:
                    await self._deps.sleep(retry_wait(error))
                continue
            except SearchUnavailable as error:
                span.fail(error.code)
                span.end()
                last = error
                if error.reason not in TRANSIENT_REASONS or attempt == MAX_ATTEMPTS:
                    break
                await self._deps.sleep(DEFAULT_RETRY_WAIT_SECONDS * attempt)
                continue
            await self._record_usage(job, context, provider.name)
            span.set_output(f"{len(results)} results")
            span.end()
            return results
        if last is None:
            raise SearchUnavailable("no_attempt")
        raise last

    async def _record_usage(self, job: JobSnapshot, context: CallContext, provider: str) -> None:
        entry = UsageEntry(
            user_id=job.user_id,
            stage=SEARCH_STAGE,
            provider=provider,
            key=context.call_key,
            model="search",
            cost_micros_usd=ESTIMATED_COST_MICROS_USD.get(provider, 0),
            job_id=job.id,
        )
        async with self._deps.transaction() as session:
            await self._deps.usage(session, entry)
