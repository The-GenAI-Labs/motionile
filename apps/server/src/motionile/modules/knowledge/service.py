import asyncio
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.engine.ai.rag import ExtractionError, detect_format
from motionile.engine.ai.search.domains import is_url_allowed
from motionile.modules.knowledge.domain import (
    FAILURE_MESSAGES,
    STALLED_INGEST_MINUTES,
    UPLOAD_FORMATS,
    FailureCode,
    SourceKind,
    SourceStatus,
    fit_title,
)
from motionile.modules.knowledge.exceptions import (
    SourceBusyError,
    SourceExistsError,
    SourceLimitReachedError,
    SourceNotFoundError,
    SourceNotReadyError,
    SourceNotRefreshableError,
    UploadTooLargeError,
    UploadUnsupportedError,
    UrlNotAllowedError,
)
from motionile.modules.knowledge.ingest import IngestionRunner
from motionile.modules.knowledge.models import RagSource
from motionile.modules.knowledge.ports import (
    KnowledgeScreening,
    Reranker,
    RetrievedPassage,
    RuntimeSettings,
    Transaction,
)
from motionile.modules.knowledge.repository import (
    DuplicateUriError,
    NewSource,
    SourceFilter,
    StoreFactory,
)
from motionile.modules.knowledge.retrieval import retrieve
from motionile.modules.knowledge.schemas import SourcePreview, SourceView
from motionile.modules.knowledge.search_repository import SearchStore
from motionile.modules.knowledge.upload import DocumentUpload
from motionile.modules.knowledge.urls import normalize_url
from motionile.modules.knowledge.views import preview_view, source_view
from motionile.modules.media import AssetInUseError, AssetKind, AssetNotFoundError, AssetService, AssetSpec
from motionile.modules.media import knowledge_document_key as document_key

logger = structlog.get_logger(__name__)

WEB_CONCURRENCY: Final = 3
WEB_TOTAL_TIMEOUT_SECONDS: Final = 75
PURGE_BATCH: Final = 500
DEFAULT_DOCUMENT_TITLE: Final = "Document"

type EnqueueIngest = Callable[[AsyncSession, UUID], None]
type SearchFactory = Callable[[AsyncSession], SearchStore]


@dataclass(frozen=True, slots=True)
class SourceListing:
    items: list[SourceView]
    next_cursor: Cursor | None


@dataclass(frozen=True, slots=True)
class WebPage:
    url: str
    title: str | None = None


@dataclass(frozen=True, slots=True)
class WebSourceRef:
    source_id: UUID
    title: str
    uri: str


@dataclass(frozen=True, slots=True)
class WebIngestResult:
    sources: list[WebSourceRef]
    skipped: int
    failed: int


def next_cursor_of(rows: Sequence[RagSource], limit: int) -> Cursor | None:
    shown = rows[:limit]
    if len(rows) > limit and shown:
        return Cursor(shown[-1].created_at, shown[-1].id)
    return None


def sniffed_format(content: bytes) -> str:
    try:
        detected = detect_format(content)
    except ExtractionError:
        raise UploadUnsupportedError("The file is empty or is not a supported document.") from None
    if detected not in UPLOAD_FORMATS:
        raise UploadUnsupportedError("Upload a PDF, Word (.docx), Markdown or plain text document.")
    return detected


class KnowledgeService:
    def __init__(  # noqa: PLR0913
        self,
        *,
        transaction: Transaction,
        store_factory: StoreFactory,
        search_factory: SearchFactory,
        assets: AssetService,
        runtime: RuntimeSettings,
        runner: IngestionRunner,
        enqueue: EnqueueIngest,
        clock: Clock,
        screening: KnowledgeScreening,
        allow_http: bool = False,
    ) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._search_factory = search_factory
        self._assets = assets
        self._runtime = runtime
        self._runner = runner
        self._enqueue = enqueue
        self._clock = clock
        self._allow_http = allow_http
        self._screening = screening

    async def upload_limit(self) -> int:
        async with self._transaction() as session:
            return (await self._runtime.limits(session)).max_upload_bytes

    async def list_sources(
        self, user_id: UUID, source_filter: SourceFilter, cursor: Cursor | None, limit: int
    ) -> SourceListing:
        async with self._transaction() as session:
            rows = await self._store_factory(session).page_sources(user_id, source_filter, cursor, limit)
            return SourceListing([source_view(row) for row in rows[:limit]], next_cursor_of(rows, limit))

    async def get_source(self, user_id: UUID, source_id: UUID) -> SourceView:
        async with self._transaction() as session:
            source = await self._store_factory(session).get_owned(user_id, source_id)
            if source is None:
                raise SourceNotFoundError
            return source_view(source)

    async def add_url(self, user_id: UUID, url: str) -> SourceView:
        normalized = normalize_url(url, allow_http=self._allow_http)
        async with self._transaction() as session:
            store = self._store_factory(session)
            await self._reserve_slot(session, user_id)
            try:
                source = await store.insert_source(
                    NewSource(id=new_id(), user_id=user_id, kind=SourceKind.URL, uri=normalized, title=None)
                )
            except DuplicateUriError:
                raise SourceExistsError from None
            self._enqueue(session, source.id)
            return source_view(source)

    async def add_document(self, user_id: UUID, upload: DocumentUpload) -> SourceView:
        source_id = new_id()
        await self._screening.screen_document(user_id, source_id, upload.content)
        detected = sniffed_format(upload.content)
        extension, content_type = UPLOAD_FORMATS[detected]
        async with self._transaction() as session:
            limits = await self._runtime.limits(session)
            if len(upload.content) > limits.max_upload_bytes:
                raise UploadTooLargeError
            await self._reserve_slot(session, user_id)
            asset = await self._assets.store_bytes(
                session,
                upload.content,
                AssetSpec(
                    key=document_key(user_id, source_id, extension),
                    kind=AssetKind.KNOWLEDGE_DOCUMENT,
                    content_type=content_type,
                    owner_user_id=user_id,
                    metadata={"format": detected},
                ),
            )
            source = await self._store_factory(session).insert_source(
                NewSource(
                    id=source_id,
                    user_id=user_id,
                    kind=SourceKind.DOCUMENT,
                    uri=None,
                    title=fit_title(upload.title, DEFAULT_DOCUMENT_TITLE),
                    asset_id=asset.id,
                    content_type=content_type,
                    byte_size=len(upload.content),
                )
            )
            self._enqueue(session, source.id)
            return source_view(source)

    async def preview(self, user_id: UUID, source_id: UUID, offset: int, limit: int) -> SourcePreview:
        async with self._transaction() as session:
            store = self._store_factory(session)
            source = await store.get_owned(user_id, source_id)
            if source is None:
                raise SourceNotFoundError
            if source.status != SourceStatus.READY.value:
                raise SourceNotReadyError
            chunks = await store.page_chunks(user_id, source_id, offset, limit)
            return preview_view(source, chunks, offset, limit)

    async def refresh(self, user_id: UUID, source_id: UUID) -> SourceView:
        async with self._transaction() as session:
            store = self._store_factory(session)
            queued = await store.queue_refresh(user_id, source_id)
            if queued is None:
                existing = await store.get_owned(user_id, source_id)
                if existing is None:
                    raise SourceNotFoundError
                if existing.kind != SourceKind.URL.value:
                    raise SourceNotRefreshableError
                raise SourceBusyError
            self._enqueue(session, queued.id)
            return source_view(queued)

    async def delete_source(self, user_id: UUID, source_id: UUID) -> None:
        async with self._transaction() as session:
            deleted = await self._store_factory(session).delete_source(user_id, source_id)
            if deleted is None:
                raise SourceNotFoundError
            if deleted.asset_id is not None:
                try:
                    await self._assets.delete(session, user_id, deleted.asset_id)
                except (AssetNotFoundError, AssetInUseError):
                    logger.warning("knowledge.asset_not_removed", source_id=str(source_id))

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
        rerank: Reranker | None = None,
    ) -> list[RetrievedPassage]:
        async def excluded(chunk_ids: Collection[UUID]) -> frozenset[UUID]:
            return await self._screening.excluded_chunks(session, chunk_ids)

        return await retrieve(
            self._search_factory(session),
            user_id=user_id,
            source_ids=source_ids,
            job_id=job_id,
            query_text=query_text,
            query_embedding=query_embedding,
            token_budget=token_budget,
            top_k=top_k,
            rerank=rerank,
            excluded=excluded,
        )

    async def chunks_by_ids(
        self, session: AsyncSession, *, user_id: UUID, chunk_ids: Collection[UUID]
    ) -> dict[UUID, RetrievedPassage]:
        found = await self._search_factory(session).passages(user_id, chunk_ids)
        hidden = await self._screening.excluded_chunks(session, list(found))
        return {chunk_id: passage for chunk_id, passage in found.items() if chunk_id not in hidden}

    async def add_web_sources(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        pages: Sequence[WebPage],
        blocklist: Iterable[str] = (),
        allowlist: Iterable[str] = (),
    ) -> WebIngestResult:
        blocked = tuple(blocklist)
        allowed = tuple(allowlist)
        async with self._transaction() as session:
            maximum = await self._runtime.max_web_results(session)
            days = await self._runtime.web_retention_days(session)
        accepted, skipped = self._accepted_pages(pages, blocked, allowed, maximum)
        expires_at = self._clock.now() + timedelta(days=days)
        source_ids = await self._register_web_sources(user_id, job_id, accepted, expires_at)
        await self._ingest_inline(source_ids, blocked, allowed)
        return await self._collect_web_sources(user_id, job_id, source_ids, skipped)

    def _accepted_pages(
        self, pages: Sequence[WebPage], blocklist: tuple[str, ...], allowlist: tuple[str, ...], maximum: int
    ) -> tuple[list[WebPage], int]:
        accepted: dict[str, WebPage] = {}
        skipped = 0
        for page in pages:
            if len(accepted) >= maximum:
                break
            if not is_url_allowed(page.url, blocklist, allowlist):
                skipped += 1
                continue
            try:
                url = normalize_url(page.url, allow_http=self._allow_http)
            except UrlNotAllowedError:
                skipped += 1
                continue
            accepted.setdefault(url, WebPage(url, page.title))
        return list(accepted.values()), skipped

    async def _register_web_sources(
        self, user_id: UUID, job_id: UUID, pages: Sequence[WebPage], expires_at: datetime
    ) -> list[UUID]:
        source_ids: list[UUID] = []
        async with self._transaction() as session:
            store = self._store_factory(session)
            existing = {source.uri: source.id for source in await store.web_sources_of_job(user_id, job_id)}
            for page in pages:
                known = existing.get(page.url)
                if known is not None:
                    source_ids.append(known)
                    continue
                source = await store.insert_source(
                    NewSource(
                        id=new_id(),
                        user_id=user_id,
                        kind=SourceKind.WEB,
                        uri=page.url,
                        title=fit_title(page.title, "") or None,
                        job_id=job_id,
                        expires_at=expires_at,
                    )
                )
                source_ids.append(source.id)
        return source_ids

    async def _ingest_inline(
        self, source_ids: Sequence[UUID], blocklist: tuple[str, ...], allowlist: tuple[str, ...]
    ) -> None:
        slots = asyncio.Semaphore(WEB_CONCURRENCY)

        async def ingest(source_id: UUID) -> None:
            async with slots:
                try:
                    await self._runner.run(source_id, patience=0, blocklist=blocklist, allowlist=allowlist)
                except Exception:
                    logger.exception("knowledge.web_ingest_failed", source_id=str(source_id))

        try:
            async with asyncio.timeout(WEB_TOTAL_TIMEOUT_SECONDS):
                await asyncio.gather(*(ingest(source_id) for source_id in source_ids))
        except TimeoutError:
            logger.warning("knowledge.web_ingest_timeout", sources=len(source_ids))

    async def _collect_web_sources(
        self, user_id: UUID, job_id: UUID, source_ids: Sequence[UUID], skipped: int
    ) -> WebIngestResult:
        wanted = set(source_ids)
        async with self._transaction() as session:
            store = self._store_factory(session)
            sources = await store.web_sources_of_job(user_id, job_id)
            ready = [
                source
                for source in sources
                if source.id in wanted and source.status == SourceStatus.READY.value and source.uri is not None
            ]
            await store.delete_unfinished_web(user_id, job_id, [source.id for source in ready])
        refs = [WebSourceRef(source.id, source.title or source.uri or "", source.uri or "") for source in ready]
        return WebIngestResult(refs, skipped, len(source_ids) - len(ready))

    async def purge_expired_web_sources(self) -> int:
        total = 0
        while True:
            async with self._transaction() as session:
                removed = await self._store_factory(session).purge_expired_web(self._clock.now(), PURGE_BATCH)
            total += removed
            if removed < PURGE_BATCH:
                return total

    async def fail_stalled(self) -> int:
        before = self._clock.now() - timedelta(minutes=STALLED_INGEST_MINUTES)
        code = FailureCode.PROCESSING_STALLED
        async with self._transaction() as session:
            return await self._store_factory(session).fail_stalled(before, code.value, FAILURE_MESSAGES[code])

    async def _reserve_slot(self, session: AsyncSession, user_id: UUID) -> None:
        store = self._store_factory(session)
        limits = await self._runtime.limits(session)
        await store.lock_quota(user_id)
        if await store.count_sources(user_id) >= limits.max_sources_per_user:
            raise SourceLimitReachedError
