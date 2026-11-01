from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.db import run_after_commit, run_after_rollback
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.engine.ai.memory import cosine_similarity
from motionile.modules.memory.models import Memory
from motionile.modules.memory.repository import Neighbour, NewMemory
from motionile.modules.memory.runtime import MemoryLimits

EPOCH = datetime(2026, 10, 31, 12, 0, tzinfo=UTC)
TICK = timedelta(seconds=1)

DEFAULT_LIMITS = MemoryLimits(
    max_per_user=50,
    max_length=300,
    recall_token_budget=600,
    recall_limit=8,
    dedup_similarity_milli=920,
    proposals_per_job=3,
)


@dataclass
class StaticMemoryRuntime:
    value: MemoryLimits = DEFAULT_LIMITS

    async def limits(self, session: AsyncSession) -> MemoryLimits:
        del session
        return self.value


@dataclass
class MemoryWorld:
    memories: dict[UUID, Memory] = field(default_factory=dict[UUID, Memory])
    disabled: set[UUID] = field(default_factory=set[UUID])
    tick: int = 0
    transactions: int = 0
    locks: list[str] = field(default_factory=list[str])

    def store(self, session: AsyncSession) -> "InMemoryMemoryStore":
        del session
        return InMemoryMemoryStore(self)

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession]:
        self.transactions += 1
        saved = {
            memory_id: (memory.kind, memory.content, memory.status, memory.embedding, memory.model)
            for memory_id, memory in self.memories.items()
        }
        existing = dict(self.memories)
        session = AsyncSession()
        try:
            yield session
        except BaseException:
            self.memories = existing
            for memory_id, (kind, content, status, embedding, model) in saved.items():
                memory = self.memories[memory_id]
                memory.kind, memory.content, memory.status, memory.embedding, memory.model = (
                    kind,
                    content,
                    status,
                    embedding,
                    model,
                )
            await run_after_rollback(session)
            raise
        else:
            await run_after_commit(session)

    def stamp(self) -> datetime:
        self.tick += 1
        return EPOCH + TICK * self.tick

    def add(  # noqa: PLR0913
        self,
        user_id: UUID,
        content: str,
        *,
        kind: str = "preference",
        status: str = "active",
        source: str = "user",
        source_ref: str | None = None,
        embedding: Sequence[float] | None = None,
        model: str | None = None,
    ) -> Memory:
        at = self.stamp()
        memory = Memory(
            id=new_id(),
            user_id=user_id,
            kind=kind,
            content=content,
            status=status,
            source=source,
            source_ref=source_ref,
            embedding=list(embedding) if embedding is not None else None,
            model=model if model is not None else ("fake-embedding" if embedding is not None else None),
            last_used_at=None,
            created_at=at,
            updated_at=at,
        )
        self.memories[memory.id] = memory
        return memory

    def of(self, user_id: UUID) -> list[Memory]:
        return sorted(
            (memory for memory in self.memories.values() if memory.user_id == user_id),
            key=lambda memory: (memory.created_at, memory.id),
        )


class InMemoryMemoryStore:
    def __init__(self, world: MemoryWorld) -> None:
        self._world = world

    async def get(self, user_id: UUID, memory_id: UUID) -> Memory | None:
        memory = self._world.memories.get(memory_id)
        return memory if memory is not None and memory.user_id == user_id else None

    async def page(
        self, user_id: UUID, kind: str | None, status: str | None, cursor: Cursor | None, limit: int
    ) -> list[Memory]:
        rows = [
            memory
            for memory in self._world.of(user_id)
            if (kind is None or memory.kind == kind) and (status is None or memory.status == status)
        ]
        rows.sort(key=lambda memory: (memory.created_at, memory.id), reverse=True)
        if cursor is not None:
            rows = [memory for memory in rows if (memory.created_at, memory.id) < (cursor.created_at, cursor.id)]
        return rows[: limit + 1]

    async def all_of(self, user_id: UUID) -> list[Memory]:
        return self._world.of(user_id)

    async def count_live(self, user_id: UUID) -> int:
        return sum(1 for memory in self._world.of(user_id) if memory.status in ("active", "proposed"))

    async def counts(self, user_id: UUID) -> dict[str, int]:
        counts: dict[str, int] = {}
        for memory in self._world.of(user_id):
            counts[memory.status] = counts.get(memory.status, 0) + 1
        return counts

    async def lock_quota(self, user_id: UUID) -> None:
        self._world.locks.append(f"quota:{user_id}")

    async def lock_origin(self, user_id: UUID, source: str, source_ref: str) -> None:
        self._world.locks.append(f"origin:{user_id}:{source}:{source_ref}")

    async def insert(self, row: NewMemory) -> Memory:
        return self._world.add(
            row.user_id,
            row.content,
            kind=row.kind,
            status=row.status,
            source=row.source,
            source_ref=row.source_ref,
            embedding=row.embedding,
            model=row.model,
        )

    async def save(self, memory: Memory) -> None:
        memory.updated_at = self._world.stamp()

    async def delete(self, user_id: UUID, memory_id: UUID) -> bool:
        memory = self._world.memories.get(memory_id)
        if memory is None or memory.user_id != user_id:
            return False
        del self._world.memories[memory_id]
        return True

    async def delete_many(self, user_id: UUID, status: str | None) -> int:
        doomed = [memory.id for memory in self._world.of(user_id) if status is None or memory.status == status]
        for memory_id in doomed:
            del self._world.memories[memory_id]
        return len(doomed)

    async def find_by_text(self, user_id: UUID, normalized: str, statuses: Sequence[str]) -> Memory | None:
        for memory in self._world.of(user_id):
            if memory.status in statuses and " ".join(memory.content.lower().split()) == normalized:
                return memory
        return None

    async def nearest(
        self, user_id: UUID, embedding: Sequence[float], model: str, statuses: Sequence[str], limit: int
    ) -> list[Neighbour]:
        scored = [
            Neighbour(
                memory.id,
                memory.kind,
                memory.content,
                memory.status,
                memory.updated_at,
                cosine_similarity(embedding, memory.embedding),
            )
            for memory in self._world.of(user_id)
            if memory.status in statuses and memory.embedding is not None and memory.model == model
        ]
        scored.sort(key=lambda neighbour: (-neighbour.similarity, neighbour.id))
        return scored[:limit]

    async def recent_active(self, user_id: UUID, limit: int) -> list[Memory]:
        active = [memory for memory in self._world.of(user_id) if memory.status == "active"]
        active.sort(key=lambda memory: (memory.updated_at, memory.id), reverse=True)
        return active[:limit]

    async def active_by_ids(self, user_id: UUID, memory_ids: Sequence[UUID]) -> list[Memory]:
        wanted = set(memory_ids)
        return [memory for memory in self._world.of(user_id) if memory.id in wanted and memory.status == "active"]

    async def touch(self, user_id: UUID, memory_ids: Sequence[UUID], at: datetime) -> None:
        for memory_id in memory_ids:
            memory = self._world.memories.get(memory_id)
            if memory is not None and memory.user_id == user_id:
                memory.last_used_at = at

    async def set_embedding(
        self, user_id: UUID, memory_id: UUID, content: str, embedding: Sequence[float], model: str
    ) -> bool:
        memory = self._world.memories.get(memory_id)
        if memory is None or memory.user_id != user_id or memory.content != content:
            return False
        memory.embedding = list(embedding)
        memory.model = model
        return True

    async def has_origin(self, user_id: UUID, source: str, source_ref: str) -> bool:
        return any(memory.source == source and memory.source_ref == source_ref for memory in self._world.of(user_id))

    async def memory_enabled(self, user_id: UUID) -> bool:
        return user_id not in self._world.disabled
