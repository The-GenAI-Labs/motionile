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
from motionile.core.ids import new_id
from motionile.engine.ai.llm.embeddings import FakeEmbedder
from motionile.engine.ai.llm.models import Embedder
from motionile.modules.knowledge.fetcher import PageFetcher
from motionile.modules.knowledge.ingest import IngestionRunner
from motionile.modules.knowledge.models import EMBEDDING_DIMENSIONS
from motionile.modules.knowledge.robots import RobotsPolicy
from motionile.modules.knowledge.service import KnowledgeService
from motionile.modules.media import AssetService

USER = UUID("01939a5e-0000-7000-8000-0000000000a1")
OTHER = UUID("01939a5e-0000-7000-8000-0000000000a2")
USER_AGENT = "MotionileBot/1.0 (+https://motionile.com/bot)"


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
    )
    return Harness(
        world, storage, http, values, limiter, runtime, tracer, ledger, clock, assets, runner, service, search, enqueued
    )


def unique_url(host: str = "example.com") -> str:
    return f"https://{host}/{new_id()}"
