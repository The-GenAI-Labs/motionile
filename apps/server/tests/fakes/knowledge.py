from collections.abc import AsyncGenerator, Collection, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.media import World

from motionile.core.http.safe_client import SafeResponse
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.engine.ai.llm.models import CallContext, LlmUnavailableError, LlmUsage
from motionile.modules.knowledge.domain import KnowledgeLimits, RetrievalLimits, SourceKind, SourceStatus
from motionile.modules.knowledge.models import RagChunk, RagSource
from motionile.modules.knowledge.ports import RetrievedPassage
from motionile.modules.knowledge.repository import (
    DuplicateContentError,
    DuplicateUriError,
    NewChunk,
    NewSource,
    ReadyValues,
    SourceFilter,
)
from motionile.modules.knowledge.search_repository import RankedChunk

EPOCH = datetime(2026, 10, 31, 12, 0, tzinfo=UTC)
OPEN = (SourceStatus.PENDING.value, SourceStatus.INGESTING.value)


@dataclass
class KnowledgeWorld:
    media: World = field(default_factory=World)
    sources: dict[UUID, RagSource] = field(default_factory=dict[UUID, RagSource])
    chunks: dict[UUID, list[RagChunk]] = field(default_factory=dict[UUID, list[RagChunk]])
    tick: int = 0

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession]:
        async with self.media.transaction() as session:
            yield session

    def store(self, session: AsyncSession) -> "InMemoryKnowledgeStore":
        del session
        return InMemoryKnowledgeStore(self)

    def stamp(self) -> datetime:
        self.tick += 1
        return EPOCH + timedelta(seconds=self.tick)

    def chunk_total(self, user_id: UUID) -> int:
        return sum(len(rows) for source_id, rows in self.chunks.items() if self.sources[source_id].user_id == user_id)

    def add_source(self, user_id: UUID, **overrides: Any) -> RagSource:
        stamp = self.stamp()
        values: dict[str, Any] = {
            "id": new_id(),
            "user_id": user_id,
            "job_id": None,
            "kind": "url",
            "uri": f"https://example.com/{new_id()}",
            "title": "Source",
            "status": "ready",
            "content_sha256": None,
            "asset_id": None,
            "content_type": None,
            "byte_size": None,
            "chunk_count": 0,
            "token_count": 0,
            "error_code": None,
            "error": None,
            "fetched_at": None,
            "expires_at": None,
            "created_at": stamp,
            "updated_at": stamp,
            **overrides,
        }
        source = RagSource(**values)
        self.sources[source.id] = source
        return source


def is_library(source: RagSource, user_id: UUID) -> bool:
    return source.user_id == user_id and source.job_id is None


class InMemoryKnowledgeStore:
    def __init__(self, world: KnowledgeWorld) -> None:
        self._world = world

    async def lock_quota(self, user_id: UUID) -> None:
        del user_id

    async def count_sources(self, user_id: UUID) -> int:
        return sum(1 for source in self._world.sources.values() if is_library(source, user_id))

    async def count_chunks(self, user_id: UUID) -> int:
        return sum(source.chunk_count for source in self._world.sources.values() if is_library(source, user_id))

    async def count_other_chunks(self, user_id: UUID, source_id: UUID) -> int:
        return sum(
            source.chunk_count
            for source in self._world.sources.values()
            if is_library(source, user_id) and source.id != source_id
        )

    async def insert_source(self, row: NewSource) -> RagSource:
        if row.kind is SourceKind.URL and any(
            source.user_id == row.user_id and source.kind == "url" and source.uri == row.uri
            for source in self._world.sources.values()
        ):
            raise DuplicateUriError
        stamp = self._world.stamp()
        source = RagSource(
            id=row.id,
            user_id=row.user_id,
            job_id=row.job_id,
            kind=row.kind.value,
            uri=row.uri,
            title=row.title,
            status="pending",
            content_sha256=None,
            asset_id=row.asset_id,
            content_type=row.content_type,
            byte_size=row.byte_size,
            chunk_count=0,
            token_count=0,
            error_code=None,
            error=None,
            fetched_at=None,
            expires_at=row.expires_at,
            created_at=stamp,
            updated_at=stamp,
        )
        self._world.sources[source.id] = source
        return source

    async def get_owned(self, user_id: UUID, source_id: UUID) -> RagSource | None:
        source = self._world.sources.get(source_id)
        return source if source is not None and is_library(source, user_id) else None

    async def get_for_ingest(self, source_id: UUID) -> RagSource | None:
        return self._world.sources.get(source_id)

    async def page_sources(
        self, user_id: UUID, source_filter: SourceFilter, cursor: Cursor | None, limit: int
    ) -> list[RagSource]:
        rows = [
            source
            for source in self._world.sources.values()
            if is_library(source, user_id)
            and (source_filter.kind is None or source.kind == source_filter.kind)
            and (source_filter.status is None or source.status == source_filter.status)
        ]
        rows.sort(key=lambda source: (source.created_at, source.id), reverse=True)
        if cursor is not None:
            rows = [source for source in rows if (source.created_at, source.id) < (cursor.created_at, cursor.id)]
        return rows[: limit + 1]

    async def claim_for_ingest(self, source_id: UUID) -> RagSource | None:
        source = self._world.sources.get(source_id)
        if source is None or source.status not in OPEN:
            return None
        source.status = "ingesting"
        source.error_code = None
        source.error = None
        return source

    async def queue_refresh(self, user_id: UUID, source_id: UUID) -> RagSource | None:
        source = await self.get_owned(user_id, source_id)
        if source is None or source.kind != "url" or source.status not in ("ready", "failed"):
            return None
        source.status = "pending"
        source.error_code = None
        source.error = None
        return source

    async def find_duplicate(self, user_id: UUID, content_sha256: bytes, excluding: UUID) -> RagSource | None:
        for source in self._world.sources.values():
            if is_library(source, user_id) and source.content_sha256 == content_sha256 and source.id != excluding:
                return source
        return None

    async def mark_ready(self, source_id: UUID, values: ReadyValues) -> bool:
        source = self._world.sources.get(source_id)
        if source is None or source.status != "ingesting":
            return False
        if source.job_id is None and any(
            other.id != source_id
            and is_library(other, source.user_id)
            and other.content_sha256 == values.content_sha256
            for other in self._world.sources.values()
        ):
            raise DuplicateContentError
        source.status = "ready"
        source.title = values.title
        source.content_sha256 = values.content_sha256
        source.content_type = values.content_type
        source.byte_size = values.byte_size
        source.chunk_count = values.chunk_count
        source.token_count = values.token_count
        source.fetched_at = values.fetched_at
        source.error_code = None
        source.error = None
        return True

    async def mark_unchanged(self, source_id: UUID, fetched_at: datetime) -> bool:
        source = self._world.sources.get(source_id)
        if source is None or source.status != "ingesting":
            return False
        source.status = "ready"
        source.fetched_at = fetched_at
        return True

    async def mark_failed(self, source_id: UUID, code: str, message: str) -> bool:
        source = self._world.sources.get(source_id)
        if source is None or source.status not in OPEN:
            return False
        source.status = "failed"
        source.error_code = code
        source.error = message
        return True

    async def replace_chunks(self, source_id: UUID, user_id: UUID, chunks: Sequence[NewChunk], model: str) -> None:
        self._world.chunks[source_id] = [
            RagChunk(
                id=chunk.id or new_id(),
                source_id=source_id,
                user_id=user_id,
                position=chunk.position,
                heading=chunk.heading,
                content=chunk.content,
                token_count=chunk.token_count,
                flagged=chunk.flagged,
                embedding=chunk.embedding,
                model=model,
            )
            for chunk in chunks
        ]

    async def delete_source(self, user_id: UUID, source_id: UUID) -> RagSource | None:
        source = await self.get_owned(user_id, source_id)
        if source is None:
            return None
        del self._world.sources[source_id]
        self._world.chunks.pop(source_id, None)
        return source

    async def page_chunks(self, user_id: UUID, source_id: UUID, offset: int, limit: int) -> list[RagChunk]:
        rows = [
            chunk
            for chunk in self._world.chunks.get(source_id, [])
            if chunk.user_id == user_id and chunk.position >= offset
        ]
        return sorted(rows, key=lambda chunk: chunk.position)[: limit + 1]

    async def sources_of(self, user_id: UUID) -> list[RagSource]:
        return sorted(
            (source for source in self._world.sources.values() if is_library(source, user_id)),
            key=lambda source: (source.created_at, source.id),
        )

    async def chunk_texts(self, user_id: UUID, source_id: UUID) -> list[str]:
        rows = [chunk for chunk in self._world.chunks.get(source_id, []) if chunk.user_id == user_id]
        return [chunk.content for chunk in sorted(rows, key=lambda chunk: chunk.position)]

    async def delete_all_of(self, user_id: UUID) -> int:
        doomed = [source_id for source_id, source in self._world.sources.items() if source.user_id == user_id]
        for source_id in doomed:
            del self._world.sources[source_id]
            self._world.chunks.pop(source_id, None)
        return len(doomed)

    async def purge_expired_web(self, now: datetime, limit: int) -> int:
        doomed = [
            source_id
            for source_id, source in self._world.sources.items()
            if source.kind == "web" and source.expires_at is not None and source.expires_at <= now
        ][:limit]
        for source_id in doomed:
            del self._world.sources[source_id]
            self._world.chunks.pop(source_id, None)
        return len(doomed)

    async def delete_unfinished_web(self, user_id: UUID, job_id: UUID, keep: Sequence[UUID]) -> int:
        doomed = [
            source_id
            for source_id, source in self._world.sources.items()
            if source.user_id == user_id and source.job_id == job_id and source.id not in keep
        ]
        for source_id in doomed:
            del self._world.sources[source_id]
            self._world.chunks.pop(source_id, None)
        return len(doomed)

    async def web_sources_of_job(self, user_id: UUID, job_id: UUID) -> list[RagSource]:
        return sorted(
            (
                source
                for source in self._world.sources.values()
                if source.user_id == user_id and source.job_id == job_id and source.kind == "web"
            ),
            key=lambda source: (source.created_at, source.id),
        )

    async def fail_stalled(self, before: datetime, code: str, message: str) -> int:
        stalled = [
            source for source in self._world.sources.values() if source.status in OPEN and source.updated_at < before
        ]
        for source in stalled:
            source.status = "failed"
            source.error_code = code
            source.error = message
        return len(stalled)


@dataclass
class ScriptedHttp:
    routes: dict[str, SafeResponse | Exception] = field(default_factory=dict[str, SafeResponse | Exception])
    calls: list[tuple[str, dict[str, str]]] = field(default_factory=list[tuple[str, dict[str, str]]])
    byte_caps: list[int | None] = field(default_factory=list[int | None])

    def respond(
        self,
        url: str,
        body: bytes = b"",
        *,
        status: int = 200,
        content_type: str = "text/html",
        final_url: str | None = None,
    ) -> None:
        headers = httpx.Headers({"content-type": content_type})
        self.routes[url] = SafeResponse(status, headers, body, final_url or url)

    async def get(
        self, url: str, *, headers: dict[str, str] | None = None, max_bytes: int | None = None
    ) -> SafeResponse:
        self.calls.append((url, dict(headers or {})))
        self.byte_caps.append(max_bytes)
        outcome = self.routes.get(url)
        if outcome is None:
            return SafeResponse(404, httpx.Headers(), b"", url)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def urls(self) -> list[str]:
        return [url for url, _ in self.calls]


@dataclass
class RecordingLimiter:
    acquired: list[tuple[str, int, int]] = field(default_factory=list[tuple[str, int, int]])
    failure: Exception | None = None

    async def acquire(self, domain: str, *, per_minute: int, patience: int) -> None:
        self.acquired.append((domain, per_minute, patience))
        if self.failure is not None:
            raise self.failure


@dataclass
class StaticRuntime:
    limits_value: KnowledgeLimits = field(
        default_factory=lambda: KnowledgeLimits(
            max_sources_per_user=50,
            max_chunks_per_user=20_000,
            max_upload_bytes=20_971_520,
            max_pages=200,
            max_characters=400_000,
            url_timeout_seconds=15,
            url_max_bytes=5_242_880,
            domain_rate_limit_per_minute=6,
        )
    )
    retrieval_value: RetrievalLimits = field(default_factory=lambda: RetrievalLimits(3000, 8, False))
    retention_days: int = 30
    max_results: int = 5

    async def limits(self, session: AsyncSession) -> KnowledgeLimits:
        del session
        return self.limits_value

    async def retrieval(self, session: AsyncSession) -> RetrievalLimits:
        del session
        return self.retrieval_value

    async def web_retention_days(self, session: AsyncSession) -> int:
        del session
        return self.retention_days

    async def max_web_results(self, session: AsyncSession) -> int:
        del session
        return self.max_results


@dataclass
class RecordedSpan:
    name: str
    summary: str
    output: str | None = None
    failure: str | None = None
    ended: bool = False

    def set_output(self, summary: str) -> None:
        self.output = summary

    def set_usage(self, usage: LlmUsage) -> None:
        del usage

    def fail(self, code: str) -> None:
        self.failure = code

    def end(self) -> None:
        self.ended = True


@dataclass
class RecordingTracer:
    spans: list[RecordedSpan] = field(default_factory=list[RecordedSpan])

    def span(self, context: CallContext, name: str, summary: str) -> RecordedSpan:
        del context
        span = RecordedSpan(name, summary)
        self.spans.append(span)
        return span


@dataclass
class UnavailableEmbedder:
    model: str = "unavailable"
    dimensions: int = 1536

    async def embed(self, texts: Sequence[str], context: CallContext) -> list[list[float]]:
        del texts, context
        raise LlmUnavailableError


@dataclass
class ScriptedSearch:
    eligible: list[UUID] = field(default_factory=list[UUID])
    vector: list[RankedChunk] = field(default_factory=list[RankedChunk])
    text: list[RankedChunk] = field(default_factory=list[RankedChunk])
    found: dict[UUID, RetrievedPassage] = field(default_factory=dict[UUID, RetrievedPassage])
    calls: list[tuple[str, UUID, Any]] = field(default_factory=list[tuple[str, UUID, Any]])

    async def eligible_source_ids(self, user_id: UUID, source_ids: Collection[UUID], job_id: UUID | None) -> list[UUID]:
        self.calls.append(("eligible", user_id, (set(source_ids), job_id)))
        return self.eligible

    async def vector_ranking(
        self, user_id: UUID, source_ids: Sequence[UUID], embedding: Sequence[float], limit: int
    ) -> list[RankedChunk]:
        self.calls.append(("vector", user_id, (list(source_ids), limit, len(embedding))))
        return self.vector

    async def text_ranking(
        self, user_id: UUID, source_ids: Sequence[UUID], query: str, limit: int
    ) -> list[RankedChunk]:
        self.calls.append(("text", user_id, (list(source_ids), query, limit)))
        return self.text

    async def passages(self, user_id: UUID, chunk_ids: Collection[UUID]) -> dict[UUID, RetrievedPassage]:
        self.calls.append(("passages", user_id, list(chunk_ids)))
        return {chunk_id: self.found[chunk_id] for chunk_id in chunk_ids if chunk_id in self.found}
