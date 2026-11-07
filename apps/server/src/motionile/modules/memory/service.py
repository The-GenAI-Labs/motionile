import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.pagination import Cursor
from motionile.engine.ai.llm.models import CallContext, Embedder, LlmError
from motionile.engine.ai.memory import (
    MemoryKindName,
    RecallCandidate,
    RecalledMemories,
    RecalledMemory,
    normalized_text,
    rank_and_pack,
    token_cost,
)
from motionile.modules.memory.content import checked_content
from motionile.modules.memory.domain import (
    EDITABLE_STATUSES,
    LIVE_STATUSES,
    MIN_FEEDBACK_CHARS,
    MemoryKind,
    MemorySource,
    MemoryStatus,
)
from motionile.modules.memory.exceptions import (
    MemoryDuplicateError,
    MemoryLimitReachedError,
    MemoryNotEditableError,
    MemoryNotFoundError,
    MemoryNotProposedError,
)
from motionile.modules.memory.models import Memory
from motionile.modules.memory.repository import MemoryStore, NewMemory, StoreFactory, Transaction
from motionile.modules.memory.runtime import RuntimeSettings
from motionile.modules.memory.schemas import (
    MemoryCountsView,
    MemoryCreateRequest,
    MemorySummaryView,
    MemoryUpdateRequest,
    MemoryView,
)
from motionile.modules.memory.screening import MemoryScreen, MemoryVerdict
from motionile.modules.safety import ContentBlockedError, ContentHeldError, SafetyUnavailableError

logger = structlog.get_logger(__name__)

RECALL_STAGE: Final = "memory_recall"
DIGEST_CHARS: Final = 16
MIN_CANDIDATE_POOL: Final = 16
POOL_PER_RESULT: Final = 4
RECENT_PER_RESULT: Final = 2
MIN_RECENT_POOL: Final = 8
ACTIVE_ONLY: Final = (MemoryStatus.ACTIVE.value,)
KIND_NAMES: Final[dict[str, MemoryKindName]] = {
    "preference": "preference",
    "fact": "fact",
    "episodic": "episodic",
}

type EnqueueEmbed = Callable[[AsyncSession, UUID, UUID], None]
type EnqueueFeedback = Callable[[AsyncSession, UUID], None]


@dataclass(frozen=True, slots=True)
class MemoryListing:
    items: list[MemoryView]
    next_cursor: Cursor | None


def next_cursor_of(rows: list[Memory], limit: int) -> Cursor | None:
    shown = rows[:limit]
    if len(rows) > limit and shown:
        return Cursor(shown[-1].created_at, shown[-1].id)
    return None


def view_of(memory: Memory) -> MemoryView:
    return MemoryView.model_validate(memory)


class MemoryService:
    def __init__(  # noqa: PLR0913
        self,
        *,
        transaction: Transaction,
        store_factory: StoreFactory,
        runtime: RuntimeSettings,
        embedder: Embedder,
        clock: Clock,
        enqueue_embed: EnqueueEmbed,
        enqueue_feedback: EnqueueFeedback,
        screen: MemoryScreen,
    ) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._runtime = runtime
        self._embedder = embedder
        self._clock = clock
        self._enqueue_embed = enqueue_embed
        self._enqueue_feedback = enqueue_feedback
        self._screen = screen

    async def list_memories(
        self, user_id: UUID, kind: MemoryKind | None, status: MemoryStatus | None, cursor: Cursor | None, limit: int
    ) -> MemoryListing:
        async with self._transaction() as session:
            rows = await self._store_factory(session).page(
                user_id, kind.value if kind else None, status.value if status else None, cursor, limit
            )
        return MemoryListing([view_of(row) for row in rows[:limit]], next_cursor_of(rows, limit))

    async def get_memory(self, user_id: UUID, memory_id: UUID) -> MemoryView:
        async with self._transaction() as session:
            memory = await self._store_factory(session).get(user_id, memory_id)
        if memory is None:
            raise MemoryNotFoundError
        return view_of(memory)

    async def create_memory(
        self, user_id: UUID, request: MemoryCreateRequest, *, status: MemoryStatus = MemoryStatus.ACTIVE
    ) -> MemoryView:
        await self._check_locally(request.content)
        if await self._screened(user_id, request.content) == "held":
            status = MemoryStatus.PROPOSED
        async with self._transaction() as session:
            store = self._store_factory(session)
            limits = await self._runtime.limits(session)
            content = checked_content(request.content, limits.max_length)
            await store.lock_quota(user_id)
            if await store.count_live(user_id) >= limits.max_per_user:
                raise MemoryLimitReachedError(extensions={"maxPerUser": limits.max_per_user})
            await self._ensure_unique(store, user_id, content, None)
            memory = await store.insert(
                NewMemory(
                    user_id=user_id,
                    kind=request.kind.value,
                    content=content,
                    status=status.value,
                    source=MemorySource.USER.value,
                )
            )
            self._enqueue_embed(session, user_id, memory.id)
            return view_of(memory)

    async def update_memory(self, user_id: UUID, memory_id: UUID, request: MemoryUpdateRequest) -> MemoryView:
        if request.content is not None:
            await self._check_locally(request.content)
        held = request.content is not None and await self._screened(user_id, request.content) == "held"
        async with self._transaction() as session:
            store = self._store_factory(session)
            memory = await self._owned(store, user_id, memory_id)
            if memory.status not in EDITABLE_STATUSES:
                raise MemoryNotEditableError
            if request.kind is not None:
                memory.kind = request.kind.value
            if request.content is not None:
                await self._replace_content(session, store, memory, request.content)
            if held:
                memory.status = MemoryStatus.PROPOSED.value
            await store.save(memory)
            return view_of(memory)

    async def approve_memory(self, user_id: UUID, memory_id: UUID, content: str | None) -> MemoryView:
        async with self._transaction() as session:
            store = self._store_factory(session)
            memory = await self._owned(store, user_id, memory_id)
            if memory.status != MemoryStatus.PROPOSED.value:
                raise MemoryNotProposedError
            final_content = content if content is not None else memory.content
            checked_content(final_content, (await self._runtime.limits(session)).max_length)
        if await self._screened(user_id, final_content) == "held":
            raise ContentHeldError
        async with self._transaction() as session:
            store = self._store_factory(session)
            memory = await self._owned(store, user_id, memory_id)
            if memory.status != MemoryStatus.PROPOSED.value:
                raise MemoryNotProposedError
            if content is not None:
                await self._replace_content(session, store, memory, content)
            memory.status = MemoryStatus.ACTIVE.value
            await store.save(memory)
            return view_of(memory)

    async def reject_memory(self, user_id: UUID, memory_id: UUID) -> MemoryView:
        async with self._transaction() as session:
            store = self._store_factory(session)
            memory = await self._owned(store, user_id, memory_id)
            if memory.status != MemoryStatus.PROPOSED.value:
                raise MemoryNotProposedError
            memory.status = MemoryStatus.REJECTED.value
            await store.save(memory)
            return view_of(memory)

    async def delete_memory(self, user_id: UUID, memory_id: UUID) -> None:
        async with self._transaction() as session:
            if not await self._store_factory(session).delete(user_id, memory_id):
                raise MemoryNotFoundError

    async def clear_memories(self, user_id: UUID, status: MemoryStatus | None) -> int:
        async with self._transaction() as session:
            return await self._store_factory(session).delete_many(user_id, status.value if status else None)

    async def summary(self, user_id: UUID) -> MemorySummaryView:
        async with self._transaction() as session:
            store = self._store_factory(session)
            counts = await store.counts(user_id)
            enabled = await store.memory_enabled(user_id)
            limits = await self._runtime.limits(session)
        return MemorySummaryView(
            memory_enabled=enabled,
            counts=MemoryCountsView(
                active=counts.get(MemoryStatus.ACTIVE.value, 0),
                proposed=counts.get(MemoryStatus.PROPOSED.value, 0),
                rejected=counts.get(MemoryStatus.REJECTED.value, 0),
            ),
            max_per_user=limits.max_per_user,
            max_length=limits.max_length,
        )

    async def propose_from_feedback(self, session: AsyncSession, user_id: UUID, job_id: UUID, comment: str) -> bool:
        if len(comment.strip()) < MIN_FEEDBACK_CHARS:
            return False
        store = self._store_factory(session)
        if not await store.memory_enabled(user_id):
            return False
        if await store.has_origin(user_id, MemorySource.FEEDBACK.value, str(job_id)):
            return False
        self._enqueue_feedback(session, job_id)
        return True

    async def recall(  # noqa: PLR0913
        self,
        session: AsyncSession,
        user_id: UUID,
        query: str | Sequence[float],
        *,
        topic: str | None = None,
        token_budget: int | None = None,
        limit: int | None = None,
        job_id: UUID | None = None,
    ) -> RecalledMemories:
        store = self._store_factory(session)
        if not await store.memory_enabled(user_id):
            return RecalledMemories()
        limits = await self._runtime.limits(session)
        budget = limits.recall_token_budget if token_budget is None else min(token_budget, limits.recall_token_budget)
        count = limits.recall_limit if limit is None else min(limit, limits.recall_limit)
        if budget <= 0 or count <= 0:
            return RecalledMemories()
        vector = await self._query_vector(user_id, query, topic, job_id)
        candidates: list[RecallCandidate] = []
        if vector is not None:
            pool = max(count * POOL_PER_RESULT, MIN_CANDIDATE_POOL)
            neighbours = await store.nearest(user_id, vector, self._embedder.model, ACTIVE_ONLY, pool)
            candidates.extend(
                RecallCandidate(item.id, KIND_NAMES[item.kind], item.content, item.updated_at, item.similarity)
                for item in neighbours
            )
        recent = await store.recent_active(user_id, max(count * RECENT_PER_RESULT, MIN_RECENT_POOL))
        candidates.extend(
            RecallCandidate(memory.id, KIND_NAMES[memory.kind], memory.content, memory.updated_at) for memory in recent
        )
        recalled = rank_and_pack(candidates, now=self._clock.now(), token_budget=budget, limit=count)
        await store.touch(user_id, recalled.ids, self._clock.now())
        return recalled

    async def recall_by_ids(
        self, session: AsyncSession, user_id: UUID, memory_ids: Sequence[UUID], *, token_budget: int | None = None
    ) -> RecalledMemories:
        store = self._store_factory(session)
        if not memory_ids or not await store.memory_enabled(user_id):
            return RecalledMemories()
        limits = await self._runtime.limits(session)
        remaining = (
            limits.recall_token_budget if token_budget is None else min(token_budget, limits.recall_token_budget)
        )
        rows = {row.id: row for row in await store.active_by_ids(user_id, memory_ids)}
        chosen: list[RecalledMemory] = []
        for memory_id in dict.fromkeys(memory_ids):
            row = rows.get(memory_id)
            if row is None or len(chosen) >= limits.recall_limit:
                continue
            cost = token_cost(row.content)
            if cost > remaining:
                continue
            remaining -= cost
            chosen.append(RecalledMemory(row.id, KIND_NAMES[row.kind], row.content, cost))
        return RecalledMemories.of(chosen)

    async def _query_vector(
        self, user_id: UUID, query: str | Sequence[float], topic: str | None, job_id: UUID | None
    ) -> list[float] | None:
        if not isinstance(query, str):
            return list(query)
        text = f"{topic}\n{query}".strip() if topic else query.strip()
        if not text:
            return None
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:DIGEST_CHARS]
        context = CallContext(user_id, None, RECALL_STAGE, f"memory-recall:{job_id or user_id}:{digest}")
        try:
            (vector,) = await self._embedder.embed([text], context)
        except LlmError as error:
            logger.warning("memory.recall_embedding_unavailable", code=error.code.value)
            return None
        return vector

    async def _check_locally(self, content: str) -> None:
        async with self._transaction() as session:
            limits = await self._runtime.limits(session)
        checked_content(content, limits.max_length)

    async def _screened(self, user_id: UUID, content: str) -> MemoryVerdict:
        verdict = await self._screen.screen(user_id, content)
        if verdict == "blocked":
            raise ContentBlockedError
        if verdict == "unavailable":
            raise SafetyUnavailableError
        return verdict

    async def _owned(self, store: MemoryStore, user_id: UUID, memory_id: UUID) -> Memory:
        memory = await store.get(user_id, memory_id)
        if memory is None:
            raise MemoryNotFoundError
        return memory

    async def _replace_content(self, session: AsyncSession, store: MemoryStore, memory: Memory, content: str) -> None:
        limits = await self._runtime.limits(session)
        cleaned = checked_content(content, limits.max_length)
        if normalized_text(cleaned) == normalized_text(memory.content):
            return
        await self._ensure_unique(store, memory.user_id, cleaned, memory.id)
        memory.content = cleaned
        memory.embedding = None
        memory.model = None
        self._enqueue_embed(session, memory.user_id, memory.id)

    async def _ensure_unique(self, store: MemoryStore, user_id: UUID, content: str, own_id: UUID | None) -> None:
        existing = await store.find_by_text(user_id, normalized_text(content), LIVE_STATUSES)
        if existing is not None and existing.id != own_id:
            raise MemoryDuplicateError
