from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.knowledge import (
    EPOCH,
    KnowledgeWorld,
    RecordingLimiter,
    RecordingTracer,
    ScriptedHttp,
    ScriptedSearch,
    StaticRuntime,
)
from tests.fakes.llm import InMemoryUsageLedger
from tests.fakes.storage import InMemoryStorage
from tests.fakes.voices import FakeKeyValue

from motionile.core.clock import FrozenClock
from motionile.core.errors import ValidationAppError
from motionile.core.ids import new_id
from motionile.engine.ai.llm.embeddings import FakeEmbedder
from motionile.engine.ai.llm.models import Embedder
from motionile.engine.ai.rag import ContentFormat, ExtractedDocument, ExtractionLimits, extract_document
from motionile.modules.knowledge.fetcher import PageFetcher
from motionile.modules.knowledge.ingest import IngestionRunner
from motionile.modules.knowledge.models import EMBEDDING_DIMENSIONS
from motionile.modules.knowledge.ports import ChunkScreening, ChunkToScreen
from motionile.modules.knowledge.robots import RobotsPolicy
from motionile.modules.knowledge.service import KnowledgeService
from motionile.modules.media import AssetService

USER = UUID("01939a5e-0000-7000-8000-0000000000a1")
OTHER = UUID("01939a5e-0000-7000-8000-0000000000a2")
USER_AGENT = "MotionileBot/1.0 (+https://motionile.com/bot)"


@dataclass
class RecordingScreening:
    refused_documents: bool = False
    dropped_texts: frozenset[str] = frozenset()
    flagged_texts: frozenset[str] = frozenset()
    held_ids: set[UUID] = field(default_factory=set[UUID])
    unavailable: bool = False
    documents: list[tuple[UUID, int]] = field(default_factory=list[tuple[UUID, int]])
    batches: list[tuple[UUID | None, bool, int]] = field(default_factory=list[tuple[UUID | None, bool, int]])
    screened_ids: list[UUID] = field(default_factory=list[UUID])

    async def screen_document(self, user_id: UUID, source_id: UUID, data: bytes) -> None:
        del source_id
        self.documents.append((user_id, len(data)))
        if self.refused_documents:
            raise ValidationAppError(code="upload_malware_detected")

    async def screen_chunks(
        self, user_id: UUID, job_id: UUID | None, *, web: bool, chunks: Sequence[ChunkToScreen]
    ) -> ChunkScreening:
        del user_id
        self.batches.append((job_id, web, len(chunks)))
        self.screened_ids.extend(chunk.chunk_id for chunk in chunks)
        dropped = frozenset(chunk.chunk_id for chunk in chunks if chunk.text in self.dropped_texts)
        flagged = frozenset(chunk.chunk_id for chunk in chunks if chunk.text in self.flagged_texts)
        return ChunkScreening(dropped=dropped, unavailable=self.unavailable, flagged=flagged)

    async def excluded_chunks(self, session: AsyncSession, chunk_ids: Collection[UUID]) -> frozenset[UUID]:
        del session
        return frozenset(chunk_id for chunk_id in chunk_ids if chunk_id in self.held_ids)


async def in_process_extract(
    data: bytes, limits: ExtractionLimits, allowed: Collection[ContentFormat]
) -> ExtractedDocument:
    return extract_document(data, limits=limits, allowed=allowed)


@dataclass
class Harness:
    world: KnowledgeWorld
    storage: InMemoryStorage
    http: ScriptedHttp
    values: FakeKeyValue
    limiter: RecordingLimiter
    runtime: StaticRuntime
    tracer: RecordingTracer
    ledger: InMemoryUsageLedger
    clock: FrozenClock
    assets: AssetService
    runner: IngestionRunner
    service: KnowledgeService
    search: ScriptedSearch
    enqueued: list[UUID] = field(default_factory=list[UUID])
    screening: RecordingScreening = field(default_factory=RecordingScreening)


def build_harness(embedder: Embedder | None = None) -> Harness:
    world = KnowledgeWorld()
    storage = InMemoryStorage()
    http = ScriptedHttp()
    values = FakeKeyValue()
    limiter = RecordingLimiter()
    runtime = StaticRuntime()
    tracer = RecordingTracer()
    ledger = InMemoryUsageLedger()
    clock = FrozenClock(EPOCH)
    screening = RecordingScreening()
    assets = AssetService(storage, world.media.asset_store)
    fetcher = PageFetcher(http, RobotsPolicy(http, values, USER_AGENT), limiter, USER_AGENT)
    runner = IngestionRunner(
        transaction=world.transaction,
        store_factory=world.store,
        assets=assets,
        fetcher=fetcher,
        embedder=embedder or FakeEmbedder(dimensions=EMBEDDING_DIMENSIONS, ledger=ledger),
        tracer=tracer,
        runtime=runtime,
        clock=clock,
        screening=screening,
        extract=in_process_extract,
    )
    search = ScriptedSearch()
    enqueued: list[UUID] = []

    def enqueue(session: AsyncSession, source_id: UUID) -> None:
        del session
        enqueued.append(source_id)

    def search_for(session: AsyncSession) -> ScriptedSearch:
        del session
        return search

    service = KnowledgeService(
        transaction=world.transaction,
        store_factory=world.store,
        search_factory=search_for,
        assets=assets,
        runtime=runtime,
        runner=runner,
        enqueue=enqueue,
        clock=clock,
        screening=screening,
    )
    return Harness(
        world,
        storage,
        http,
        values,
        limiter,
        runtime,
        tracer,
        ledger,
        clock,
        assets,
        runner,
        service,
        search,
        enqueued,
        screening,
    )


def unique_url(host: str = "example.com") -> str:
    return f"https://{host}/{new_id()}"
