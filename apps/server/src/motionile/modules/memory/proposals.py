from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final
from uuid import UUID

import structlog

from motionile.core.clock import Clock
from motionile.engine.ai.llm.models import CallContext, Embedder
from motionile.engine.ai.memory import (
    MAX_CANDIDATE_CHARS,
    Disposition,
    ExtractionLimits,
    ExtractionRequest,
    MemoryCandidate,
    MemoryExtractor,
    UserText,
    UserTextSource,
    cosine_similarity,
    disposition_of,
    normalized_text,
    threshold_of,
)
from motionile.modules.memory.domain import LIVE_STATUSES, MemoryStatus
from motionile.modules.memory.repository import MemoryStore, NewMemory, StoreFactory, Transaction
from motionile.modules.memory.runtime import MemoryLimits, RuntimeSettings
from motionile.modules.memory.screening import MemoryScreen
from motionile.modules.memory.sources import UserTextSources

logger = structlog.get_logger(__name__)

PROPOSE_STAGE: Final = "memory_propose"
REJECTED: Final = (MemoryStatus.REJECTED.value,)


class ProposalOrigin(StrEnum):
    JOB = "job"
    FEEDBACK = "feedback"


SOURCES_BY_ORIGIN: Final[dict[ProposalOrigin, frozenset[UserTextSource]]] = {
    ProposalOrigin.JOB: frozenset({"query", "storyboard_edit", "revision"}),
    ProposalOrigin.FEEDBACK: frozenset({"feedback"}),
}


@dataclass(frozen=True, slots=True)
class Plan:
    user_id: UUID
    texts: list[UserText]
    limits: MemoryLimits


@dataclass(frozen=True, slots=True)
class Pending:
    candidate: MemoryCandidate
    vector: list[float]


class MemoryProposer:
    def __init__(  # noqa: PLR0913
        self,
        *,
        transaction: Transaction,
        store_factory: StoreFactory,
        runtime: RuntimeSettings,
        extractor: MemoryExtractor,
        embedder: Embedder,
        sources: UserTextSources,
        clock: Clock,
        screen: MemoryScreen,
    ) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._runtime = runtime
        self._extractor = extractor
        self._embedder = embedder
        self._sources = sources
        self._clock = clock
        self._screen = screen

    async def propose(self, job_id: UUID, origin: ProposalOrigin) -> int:
        plan = await self._plan(job_id, origin)
        if plan is None:
            return 0
        context = CallContext(plan.user_id, None, PROPOSE_STAGE, f"memory:{origin.value}:{job_id}")
        screened = await self._extractor.extract(
            ExtractionRequest(
                plan.texts,
                ExtractionLimits(plan.limits.proposals_per_job, min(plan.limits.max_length, MAX_CANDIDATE_CHARS)),
                context,
            )
        )
        kept = await self._safe(plan.user_id, screened.kept)
        if not kept:
            return 0
        vectors = await self._embedder.embed(
            [candidate.content for candidate in kept],
            CallContext(plan.user_id, None, PROPOSE_STAGE, f"{context.call_key}:embed"),
        )
        pending = [Pending(candidate, vector) for candidate, vector in zip(kept, vectors, strict=True)]
        return await self._store(plan, job_id, origin, pending)

    async def _safe(self, user_id: UUID, candidates: Sequence[MemoryCandidate]) -> list[MemoryCandidate]:
        kept: list[MemoryCandidate] = []
        for candidate in candidates:
            verdict = await self._screen.screen(user_id, candidate.content)
            if verdict == "unavailable":
                logger.warning("memory.proposal_safety_unavailable")
                return []
            if verdict == "blocked":
                logger.info("memory.proposal_refused")
                continue
            kept.append(candidate)
        return kept

    async def _plan(self, job_id: UUID, origin: ProposalOrigin) -> Plan | None:
        async with self._transaction() as session:
            loaded = await self._sources.load(session, job_id)
            if loaded is None:
                return None
            store = self._store_factory(session)
            if not await store.memory_enabled(loaded.user_id):
                return None
            if await store.has_origin(loaded.user_id, origin.value, str(job_id)):
                return None
            limits = await self._runtime.limits(session)
        allowed = SOURCES_BY_ORIGIN[origin]
        texts = [item for item in loaded.items if item.source in allowed]
        if not texts or limits.proposals_per_job <= 0:
            return None
        return Plan(loaded.user_id, texts, limits)

    async def _store(self, plan: Plan, job_id: UUID, origin: ProposalOrigin, pending: Sequence[Pending]) -> int:
        reference = str(job_id)
        async with self._transaction() as session:
            store = self._store_factory(session)
            await store.lock_origin(plan.user_id, origin.value, reference)
            if await store.has_origin(plan.user_id, origin.value, reference):
                return 0
            await store.lock_quota(plan.user_id)
            live = await store.count_live(plan.user_id)
            accepted: list[list[float]] = []
            created = 0
            for item in pending:
                if live >= plan.limits.max_per_user:
                    break
                disposition = await self._disposition(store, plan, item, accepted)
                logger.info("memory.candidate_disposed", disposition=disposition.value, origin=origin.value)
                if disposition is not Disposition.NEW:
                    continue
                await store.insert(
                    NewMemory(
                        user_id=plan.user_id,
                        kind=item.candidate.kind,
                        content=item.candidate.content,
                        status=MemoryStatus.PROPOSED.value,
                        source=origin.value,
                        source_ref=reference,
                        embedding=item.vector,
                        model=self._embedder.model,
                    )
                )
                accepted.append(item.vector)
                live += 1
                created += 1
            return created

    async def _disposition(
        self, store: MemoryStore, plan: Plan, item: Pending, accepted: Sequence[Sequence[float]]
    ) -> Disposition:
        user_id = plan.user_id
        normalized = normalized_text(item.candidate.content)
        if await store.find_by_text(user_id, normalized, REJECTED) is not None:
            return Disposition.SUPPRESSED
        if await store.find_by_text(user_id, normalized, LIVE_STATUSES) is not None:
            return Disposition.MERGED
        model = self._embedder.model
        live = await store.nearest(user_id, item.vector, model, LIVE_STATUSES, 1)
        rejected = await store.nearest(user_id, item.vector, model, REJECTED, 1)
        similarities = [neighbour.similarity for neighbour in live]
        similarities.extend(cosine_similarity(item.vector, vector) for vector in accepted)
        live_similarity = max(similarities) if similarities else None
        rejected_similarity = rejected[0].similarity if rejected else None
        return disposition_of(live_similarity, rejected_similarity, threshold_of(plan.limits.dedup_similarity_milli))
