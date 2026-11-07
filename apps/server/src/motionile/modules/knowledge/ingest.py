import asyncio
import hashlib
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit
from uuid import UUID

import structlog

from motionile.core.clock import Clock
from motionile.core.ids import new_id
from motionile.core.storage.base import ObjectNotFoundError
from motionile.engine.ai.llm.models import CallContext, Embedder, LlmError, Tracer
from motionile.engine.ai.rag import (
    ALL_FORMATS,
    Chunk,
    ContentFormat,
    ExtractedDocument,
    ExtractionError,
    ExtractionLimits,
    chunk_document,
    scan_text,
)
from motionile.modules.knowledge.domain import (
    EMBED_BATCH_SIZE,
    EXTRACTION_FAILURES,
    FailureCode,
    IngestFailure,
    KnowledgeLimits,
    SourceKind,
    fit_title,
)
from motionile.modules.knowledge.fetcher import FetchLimits, PageFetcher
from motionile.modules.knowledge.models import RagSource
from motionile.modules.knowledge.ports import (
    ChunkToScreen,
    DocumentExtractor,
    KnowledgeScreening,
    RuntimeSettings,
    Transaction,
)
from motionile.modules.knowledge.repository import DuplicateContentError, NewChunk, ReadyValues, StoreFactory
from motionile.modules.media import AssetNotFoundError, AssetService

logger = structlog.get_logger(__name__)

EXTRACT_TIMEOUT_SECONDS: Final = 45
EMBED_STAGE: Final = "embed"
DOCUMENT_FORMATS: Final[frozenset[ContentFormat]] = frozenset({"pdf", "docx", "markdown", "text"})
DEFAULT_PATIENCE: Final = 3


@dataclass(frozen=True, slots=True)
class SourceSnapshot:
    id: UUID
    user_id: UUID
    job_id: UUID | None
    kind: SourceKind
    uri: str | None
    title: str | None
    asset_id: UUID | None
    content_sha256: bytes | None
    chunk_count: int

    @classmethod
    def of(cls, source: RagSource) -> "SourceSnapshot":
        return cls(
            id=source.id,
            user_id=source.user_id,
            job_id=source.job_id,
            kind=SourceKind(source.kind),
            uri=source.uri,
            title=source.title,
            asset_id=source.asset_id,
            content_sha256=source.content_sha256,
            chunk_count=source.chunk_count,
        )


@dataclass(frozen=True, slots=True)
class Destinations:
    patience: int
    blocklist: tuple[str, ...] = ()
    allowlist: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RawContent:
    data: bytes
    content_type: str | None


def prepare_chunks(document: ExtractedDocument) -> list[tuple[Chunk, bool]]:
    return [(chunk, scan_text(chunk.text).flagged) for chunk in chunk_document(document)]


def fallback_title(snapshot: SourceSnapshot) -> str:
    if snapshot.uri:
        host = urlsplit(snapshot.uri).hostname
        if host:
            return host
    return "Document"


def resolved_title(snapshot: SourceSnapshot, document: ExtractedDocument) -> str:
    if snapshot.kind is SourceKind.URL:
        preferred = document.title or snapshot.title
    else:
        preferred = snapshot.title or document.title
    return fit_title(preferred, fallback_title(snapshot))


class IngestionRunner:
    def __init__(  # noqa: PLR0913
        self,
        *,
        transaction: Transaction,
        store_factory: StoreFactory,
        assets: AssetService,
        fetcher: PageFetcher,
        embedder: Embedder,
        tracer: Tracer,
        runtime: RuntimeSettings,
        clock: Clock,
        screening: KnowledgeScreening,
        extract: DocumentExtractor,
    ) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._assets = assets
        self._fetcher = fetcher
        self._embedder = embedder
        self._tracer = tracer
        self._runtime = runtime
        self._clock = clock
        self._screening = screening
        self._extract_document = extract

    async def run(
        self,
        source_id: UUID,
        *,
        patience: int = DEFAULT_PATIENCE,
        blocklist: tuple[str, ...] = (),
        allowlist: tuple[str, ...] = (),
    ) -> None:
        async with self._transaction() as session:
            claimed = await self._store_factory(session).claim_for_ingest(source_id)
            if claimed is None:
                return
            snapshot = SourceSnapshot.of(claimed)
            limits = await self._runtime.limits(session)
        try:
            await self._ingest(snapshot, limits, Destinations(patience, blocklist, allowlist))
        except IngestFailure as failure:
            await self._fail(snapshot.id, failure)

    async def _fail(self, source_id: UUID, failure: IngestFailure) -> None:
        logger.info("knowledge.ingest_failed", source_id=str(source_id), code=failure.code.value)
        async with self._transaction() as session:
            await self._store_factory(session).mark_failed(source_id, failure.code.value, failure.message)

    async def _ingest(self, snapshot: SourceSnapshot, limits: KnowledgeLimits, destinations: Destinations) -> None:
        raw = await self._load(snapshot, limits, destinations)
        document = await self._extract(snapshot, raw.data, limits)
        digest = hashlib.sha256(document.text().encode("utf-8")).digest()
        if snapshot.content_sha256 == digest and snapshot.chunk_count > 0:
            await self._unchanged(snapshot)
            return
        prepared = await self._screened(snapshot, await asyncio.to_thread(prepare_chunks, document))
        await self._check_room(snapshot, digest, len(prepared), limits)
        vectors = await self._embed(snapshot, digest, [chunk.text for _, chunk, _ in prepared])
        rows = [
            NewChunk(
                position=chunk.position,
                heading=chunk.heading,
                content=chunk.text,
                token_count=chunk.token_count,
                flagged=flagged,
                embedding=vector,
                id=chunk_id,
            )
            for (chunk_id, chunk, flagged), vector in zip(prepared, vectors, strict=True)
        ]
        values = ReadyValues(
            title=resolved_title(snapshot, document),
            content_sha256=digest,
            content_type=raw.content_type,
            byte_size=len(raw.data),
            chunk_count=len(rows),
            token_count=sum(row.token_count for row in rows),
            fetched_at=self._clock.now(),
        )
        await self._store(snapshot, values, rows, limits)

    async def _unchanged(self, snapshot: SourceSnapshot) -> None:
        async with self._transaction() as session:
            await self._store_factory(session).mark_unchanged(snapshot.id, self._clock.now())

    async def _load(self, snapshot: SourceSnapshot, limits: KnowledgeLimits, destinations: Destinations) -> RawContent:
        if snapshot.kind is SourceKind.DOCUMENT:
            return await self._read_document(snapshot)
        if snapshot.uri is None:
            raise IngestFailure(FailureCode.URL_BLOCKED)
        page = await self._fetcher.fetch(
            snapshot.uri,
            FetchLimits(
                timeout_seconds=limits.url_timeout_seconds,
                max_bytes=limits.url_max_bytes,
                per_minute=limits.domain_rate_limit_per_minute,
                patience=destinations.patience,
                blocklist=destinations.blocklist,
                allowlist=destinations.allowlist,
            ),
        )
        return RawContent(page.content, page.content_type)

    async def _read_document(self, snapshot: SourceSnapshot) -> RawContent:
        if snapshot.asset_id is None:
            raise IngestFailure(FailureCode.DOCUMENT_MISSING)
        try:
            async with self._transaction() as session:
                asset = await self._assets.get(session, snapshot.user_id, snapshot.asset_id)
            data = await self._assets.read_bytes(asset)
        except (AssetNotFoundError, ObjectNotFoundError):
            raise IngestFailure(FailureCode.DOCUMENT_MISSING) from None
        return RawContent(data, asset.content_type)

    async def _extract(self, snapshot: SourceSnapshot, data: bytes, limits: KnowledgeLimits) -> ExtractedDocument:
        is_document = snapshot.kind is SourceKind.DOCUMENT
        extraction = ExtractionLimits(
            max_bytes=limits.max_upload_bytes if is_document else limits.url_max_bytes,
            max_pages=limits.max_pages,
            max_characters=limits.max_characters,
            truncate_characters=not is_document,
        )
        allowed = DOCUMENT_FORMATS if is_document else ALL_FORMATS
        try:
            async with asyncio.timeout(EXTRACT_TIMEOUT_SECONDS):
                return await self._extract_document(data, extraction, allowed)
        except TimeoutError:
            raise IngestFailure(FailureCode.EXTRACTION_TIMEOUT) from None
        except ExtractionError as error:
            logger.info(
                "knowledge.extraction_rejected", source_id=str(snapshot.id), code=error.code, reason=error.reason
            )
            raise IngestFailure(EXTRACTION_FAILURES.get(error.code, FailureCode.EXTRACTION_FAILED)) from None

    async def _screened(
        self, snapshot: SourceSnapshot, prepared: list[tuple[Chunk, bool]]
    ) -> list[tuple[UUID, Chunk, bool]]:
        if not prepared:
            raise IngestFailure(FailureCode.NO_EXTRACTABLE_TEXT)
        identified = [(new_id(), chunk, flagged) for chunk, flagged in prepared]
        screening = await self._screening.screen_chunks(
            snapshot.user_id,
            snapshot.job_id,
            web=snapshot.job_id is not None and snapshot.kind is SourceKind.URL,
            chunks=[ChunkToScreen(chunk_id, chunk.text) for chunk_id, chunk, _ in identified],
        )
        if screening.unavailable:
            raise IngestFailure(FailureCode.SAFETY_UNAVAILABLE)
        kept = [
            (chunk_id, chunk, flagged or chunk_id in screening.flagged)
            for chunk_id, chunk, flagged in identified
            if chunk_id not in screening.dropped
        ]
        if screening.dropped:
            logger.info("knowledge.chunks_refused", source_id=str(snapshot.id), refused=len(screening.dropped))
        if not kept:
            raise IngestFailure(FailureCode.CONTENT_REFUSED)
        return kept

    async def _check_room(
        self, snapshot: SourceSnapshot, digest: bytes, chunk_total: int, limits: KnowledgeLimits
    ) -> None:
        if snapshot.job_id is not None:
            return
        async with self._transaction() as session:
            store = self._store_factory(session)
            duplicate = await store.find_duplicate(snapshot.user_id, digest, snapshot.id)
            if duplicate is not None:
                title = fit_title(duplicate.title, "your library")
                raise IngestFailure(
                    FailureCode.DUPLICATE_CONTENT,
                    message=f"This content is already in your library as “{title}”.",
                )
            existing = await store.count_chunks(snapshot.user_id)
        if existing - snapshot.chunk_count + chunk_total > limits.max_chunks_per_user:
            raise IngestFailure(FailureCode.CHUNK_LIMIT)

    async def _embed(self, snapshot: SourceSnapshot, digest: bytes, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for batch_index, start in enumerate(range(0, len(texts), EMBED_BATCH_SIZE)):
            batch = texts[start : start + EMBED_BATCH_SIZE]
            context = CallContext(
                user_id=snapshot.user_id,
                job_id=snapshot.job_id,
                stage=EMBED_STAGE,
                call_key=f"knowledge:{snapshot.id}:{digest.hex()[:16]}:{batch_index}",
            )
            span = self._tracer.span(context, "knowledge.embed", f"{len(batch)} chunks")
            try:
                produced = await self._embedder.embed(batch, context)
            except LlmError as error:
                span.fail(error.code.value)
                span.end()
                raise IngestFailure(FailureCode.EMBEDDING_UNAVAILABLE) from None
            if len(produced) != len(batch) or any(len(vector) != self._embedder.dimensions for vector in produced):
                span.fail("embedding_shape_invalid")
                span.end()
                raise IngestFailure(FailureCode.EMBEDDING_UNAVAILABLE)
            span.set_output(f"{len(produced)} vectors")
            span.end()
            vectors.extend(produced)
        return vectors

    async def _store(
        self, snapshot: SourceSnapshot, values: ReadyValues, rows: list[NewChunk], limits: KnowledgeLimits
    ) -> None:
        async with self._transaction() as session:
            store = self._store_factory(session)
            if snapshot.job_id is None:
                await store.lock_quota(snapshot.user_id)
                if (
                    await store.count_other_chunks(snapshot.user_id, snapshot.id) + len(rows)
                    > limits.max_chunks_per_user
                ):
                    raise IngestFailure(FailureCode.CHUNK_LIMIT)
            try:
                marked = await store.mark_ready(snapshot.id, values)
            except DuplicateContentError:
                raise IngestFailure(FailureCode.DUPLICATE_CONTENT) from None
            if not marked:
                logger.info("knowledge.ingest_discarded", source_id=str(snapshot.id))
                return
            await store.replace_chunks(snapshot.id, snapshot.user_id, rows, self._embedder.model)
