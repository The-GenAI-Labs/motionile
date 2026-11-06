from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.llm import InMemoryUsageLedger
from tests.fakes.memory import DEFAULT_LIMITS, EPOCH, MemoryWorld, StaticMemoryRuntime
from tests.unit.engine.ai.support import ScriptedClient, StaticPrompts

from motionile.core.clock import FrozenClock
from motionile.core.db import after_commit
from motionile.engine.ai.guardrails import GuardResult, InputKind
from motionile.engine.ai.llm.embeddings import FakeEmbedder
from motionile.engine.ai.llm.models import CallContext, Embedder
from motionile.engine.ai.memory import MemoryExtraction, MemoryExtractor, UserText
from motionile.modules.memory.embeddings import MemoryEmbeddings
from motionile.modules.memory.proposals import MemoryProposer
from motionile.modules.memory.runtime import MemoryLimits
from motionile.modules.memory.screening import MemoryVerdict
from motionile.modules.memory.service import MemoryService
from motionile.modules.memory.sources import JobUserTexts, UserTextSources

USER = UUID("01939a5e-0000-7000-8000-0000000000b1")
OTHER = UUID("01939a5e-0000-7000-8000-0000000000b2")
JOB = UUID("01939a5e-0000-7000-8000-0000000000c1")
DIMENSIONS = 256


class AllowingGuard:
    async def check(self, text: str, context: CallContext, kind: InputKind) -> GuardResult:
        del text, context, kind
        return GuardResult.allow()


def extraction(*contents: str) -> MemoryExtraction:
    return MemoryExtraction.model_validate(
        {"candidates": [{"kind": "preference", "content": content} for content in contents]}
    )


@dataclass
class ScriptedMemoryScreen:
    verdicts: dict[str, MemoryVerdict] = field(default_factory=dict[str, MemoryVerdict])
    seen: list[str] = field(default_factory=list[str])

    async def screen(self, user_id: UUID, content: str) -> MemoryVerdict:
        del user_id
        self.seen.append(content)
        return self.verdicts.get(content, "allowed")


@dataclass
class Harness:
    world: MemoryWorld
    runtime: StaticMemoryRuntime
    clock: FrozenClock
    ledger: InMemoryUsageLedger
    embedder: Embedder
    sources: UserTextSources
    client: ScriptedClient
    service: MemoryService
    embeddings: MemoryEmbeddings
    proposer: MemoryProposer
    embeds: list[tuple[UUID, UUID]] = field(default_factory=list[tuple[UUID, UUID]])
    feedback: list[UUID] = field(default_factory=list[UUID])
    texts: dict[UUID, JobUserTexts] = field(default_factory=dict[UUID, JobUserTexts])
    screen: ScriptedMemoryScreen = field(default_factory=ScriptedMemoryScreen)

    def with_texts(self, *items: UserText, user_id: UUID = USER, job_id: UUID = JOB) -> None:
        self.texts[job_id] = JobUserTexts(user_id, list(items))

    async def vector_of(self, text: str) -> list[float]:
        (vector,) = await self.embedder.embed([text], CallContext(USER, None, "test", f"test:{text}"))
        return vector

    async def embedded(self, user_id: UUID, content: str, **fields: str) -> UUID:
        memory = self.world.add(
            user_id, content, embedding=await self.vector_of(content), model=self.embedder.model, **fields
        )
        return memory.id


def build_harness(
    *script: MemoryExtraction | Exception, limits: MemoryLimits = DEFAULT_LIMITS, embedder: Embedder | None = None
) -> Harness:
    world = MemoryWorld()
    static = StaticMemoryRuntime(limits)
    clock = FrozenClock(EPOCH)
    ledger = InMemoryUsageLedger()
    embedder = embedder or FakeEmbedder(dimensions=DIMENSIONS, ledger=ledger)
    sources = UserTextSources()
    embeds: list[tuple[UUID, UUID]] = []
    feedback: list[UUID] = []
    texts: dict[UUID, JobUserTexts] = {}

    def enqueue_embed(session: AsyncSession, user_id: UUID, memory_id: UUID) -> None:
        async def record() -> None:
            embeds.append((user_id, memory_id))

        after_commit(session, record)

    def enqueue_feedback(session: AsyncSession, job_id: UUID) -> None:
        async def record() -> None:
            feedback.append(job_id)

        after_commit(session, record)

    async def load(session: AsyncSession, job_id: UUID) -> JobUserTexts | None:
        del session
        return texts.get(job_id)

    sources.register("test", load)
    client = ScriptedClient(*script)
    screen = ScriptedMemoryScreen()
    return Harness(
        world=world,
        runtime=static,
        clock=clock,
        ledger=ledger,
        embedder=embedder,
        sources=sources,
        client=client,
        service=MemoryService(
            transaction=world.transaction,
            store_factory=world.store,
            runtime=static,
            embedder=embedder,
            clock=clock,
            enqueue_embed=enqueue_embed,
            enqueue_feedback=enqueue_feedback,
            screen=screen,
        ),
        embeddings=MemoryEmbeddings(world.transaction, world.store, embedder),
        proposer=MemoryProposer(
            transaction=world.transaction,
            store_factory=world.store,
            runtime=static,
            extractor=MemoryExtractor(client, StaticPrompts(), AllowingGuard()),
            embedder=embedder,
            sources=sources,
            clock=clock,
            screen=screen,
        ),
        embeds=embeds,
        feedback=feedback,
        texts=texts,
        screen=screen,
    )
