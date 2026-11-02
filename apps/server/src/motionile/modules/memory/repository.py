from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Protocol, cast
from uuid import UUID

from sqlalchemy import ColumnElement, Float, delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor, keyset_page
from motionile.modules.memory.domain import LIVE_STATUSES
from motionile.modules.memory.models import Memory
from motionile.modules.users import UserPreference

COSINE_DISTANCE: Final = "<=>"
QUOTA_LOCK_NAMESPACE: Final = "memory.quota"
ORIGIN_LOCK_NAMESPACE: Final = "memory.origin"
MAX_SCAN_TUPLES: Final = 20_000
FRESH_ROWS: Final = {"populate_existing": True}
WHITESPACE_RUN: Final = r"\s+"

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type StoreFactory = Callable[[AsyncSession], MemoryStore]


@dataclass(frozen=True, slots=True)
class NewMemory:
    user_id: UUID
    kind: str
    content: str
    status: str
    source: str
    source_ref: str | None = None
    embedding: Sequence[float] | None = None
    model: str | None = None


@dataclass(frozen=True, slots=True)
class Neighbour:
    id: UUID
    kind: str
    content: str
    status: str
    updated_at: datetime
    similarity: float


class MemoryStore(Protocol):
    async def get(self, user_id: UUID, memory_id: UUID) -> Memory | None: ...

    async def page(
        self, user_id: UUID, kind: str | None, status: str | None, cursor: Cursor | None, limit: int
    ) -> list[Memory]: ...

    async def all_of(self, user_id: UUID) -> list[Memory]: ...

    async def count_live(self, user_id: UUID) -> int: ...

    async def counts(self, user_id: UUID) -> dict[str, int]: ...

    async def lock_quota(self, user_id: UUID) -> None: ...

    async def lock_origin(self, user_id: UUID, source: str, source_ref: str) -> None: ...

    async def insert(self, row: NewMemory) -> Memory: ...

    async def save(self, memory: Memory) -> None: ...

    async def delete(self, user_id: UUID, memory_id: UUID) -> bool: ...

    async def delete_many(self, user_id: UUID, status: str | None) -> int: ...

    async def find_by_text(self, user_id: UUID, normalized: str, statuses: Sequence[str]) -> Memory | None: ...

    async def nearest(
        self, user_id: UUID, embedding: Sequence[float], model: str, statuses: Sequence[str], limit: int
    ) -> list[Neighbour]: ...

    async def recent_active(self, user_id: UUID, limit: int) -> list[Memory]: ...

    async def active_by_ids(self, user_id: UUID, memory_ids: Sequence[UUID]) -> list[Memory]: ...

    async def touch(self, user_id: UUID, memory_ids: Sequence[UUID], at: datetime) -> None: ...

    async def set_embedding(
        self, user_id: UUID, memory_id: UUID, content: str, embedding: Sequence[float], model: str
    ) -> bool: ...

    async def has_origin(self, user_id: UUID, source: str, source_ref: str) -> bool: ...

    async def memory_enabled(self, user_id: UUID) -> bool: ...


class SqlMemoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: UUID, memory_id: UUID) -> Memory | None:
        statement = (
            select(Memory).where(Memory.id == memory_id, Memory.user_id == user_id).execution_options(**FRESH_ROWS)
        )
        return await self.session.scalar(statement)

    async def page(
        self, user_id: UUID, kind: str | None, status: str | None, cursor: Cursor | None, limit: int
    ) -> list[Memory]:
        statement = select(Memory).where(Memory.user_id == user_id)
        if kind is not None:
            statement = statement.where(Memory.kind == kind)
        if status is not None:
            statement = statement.where(Memory.status == status)
        paged = keyset_page(statement, created_at=Memory.created_at, id_=Memory.id, cursor=cursor, limit=limit)
        return list(await self.session.scalars(paged.execution_options(**FRESH_ROWS)))

    async def all_of(self, user_id: UUID) -> list[Memory]:
        statement = (
            select(Memory)
            .where(Memory.user_id == user_id)
            .order_by(Memory.created_at, Memory.id)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self.session.scalars(statement))

    async def count_live(self, user_id: UUID) -> int:
        statement = (
            select(func.count()).select_from(Memory).where(Memory.user_id == user_id, Memory.status.in_(LIVE_STATUSES))
        )
        return int(await self.session.scalar(statement) or 0)

    async def counts(self, user_id: UUID) -> dict[str, int]:
        statement = select(Memory.status, func.count()).where(Memory.user_id == user_id).group_by(Memory.status)
        return {status: int(count) for status, count in await self.session.execute(statement)}

    async def lock_quota(self, user_id: UUID) -> None:
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"),
            {"name": f"{QUOTA_LOCK_NAMESPACE}:{user_id}"},
        )

    async def lock_origin(self, user_id: UUID, source: str, source_ref: str) -> None:
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"),
            {"name": f"{ORIGIN_LOCK_NAMESPACE}:{user_id}:{source}:{source_ref}"},
        )

    async def insert(self, row: NewMemory) -> Memory:
        memory = Memory(
            id=new_id(),
            user_id=row.user_id,
            kind=row.kind,
            content=row.content,
            status=row.status,
            source=row.source,
            source_ref=row.source_ref,
            embedding=list(row.embedding) if row.embedding is not None else None,
            model=row.model,
        )
        self.session.add(memory)
        await self.session.flush()
        await self.session.refresh(memory)
        return memory

    async def save(self, memory: Memory) -> None:
        await self.session.flush()
        await self.session.refresh(memory)

    async def delete(self, user_id: UUID, memory_id: UUID) -> bool:
        statement = delete(Memory).where(Memory.id == memory_id, Memory.user_id == user_id).returning(Memory.id)
        return await self.session.scalar(statement) is not None

    async def delete_many(self, user_id: UUID, status: str | None) -> int:
        statement = delete(Memory).where(Memory.user_id == user_id)
        if status is not None:
            statement = statement.where(Memory.status == status)
        removed = await self.session.scalars(statement.returning(Memory.id))
        return len(list(removed))

    async def find_by_text(self, user_id: UUID, normalized: str, statuses: Sequence[str]) -> Memory | None:
        flattened = func.lower(func.btrim(func.regexp_replace(Memory.content, WHITESPACE_RUN, " ", "g")))
        statement = (
            select(Memory)
            .where(Memory.user_id == user_id, Memory.status.in_(list(statuses)), flattened == normalized)
            .order_by(Memory.created_at, Memory.id)
            .limit(1)
            .execution_options(**FRESH_ROWS)
        )
        return await self.session.scalar(statement)

    async def nearest(
        self, user_id: UUID, embedding: Sequence[float], model: str, statuses: Sequence[str], limit: int
    ) -> list[Neighbour]:
        await self.session.execute(
            text(
                "SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true), "
                "set_config('hnsw.max_scan_tuples', :tuples, true)"
            ),
            {"tuples": str(MAX_SCAN_TUPLES)},
        )
        distance = cast(
            "ColumnElement[float]", Memory.embedding.op(COSINE_DISTANCE, return_type=Float)(list(embedding))
        )
        statement = (
            select(Memory.id, Memory.kind, Memory.content, Memory.status, Memory.updated_at, distance.label("distance"))
            .where(
                Memory.user_id == user_id,
                Memory.status.in_(list(statuses)),
                Memory.embedding.is_not(None),
                Memory.model == model,
            )
            .order_by(distance, Memory.id)
            .limit(limit)
        )
        return [
            Neighbour(row.id, row.kind, row.content, row.status, row.updated_at, 1.0 - float(row.distance))
            for row in await self.session.execute(statement)
        ]

    async def recent_active(self, user_id: UUID, limit: int) -> list[Memory]:
        statement = (
            select(Memory)
            .where(Memory.user_id == user_id, Memory.status == "active")
            .order_by(Memory.updated_at.desc(), Memory.id.desc())
            .limit(limit)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self.session.scalars(statement))

    async def active_by_ids(self, user_id: UUID, memory_ids: Sequence[UUID]) -> list[Memory]:
        if not memory_ids:
            return []
        statement = (
            select(Memory)
            .where(Memory.user_id == user_id, Memory.status == "active", Memory.id.in_(list(memory_ids)))
            .execution_options(**FRESH_ROWS)
        )
        return list(await self.session.scalars(statement))

    async def touch(self, user_id: UUID, memory_ids: Sequence[UUID], at: datetime) -> None:
        if not memory_ids:
            return
        statement = (
            update(Memory)
            .where(Memory.user_id == user_id, Memory.id.in_(list(memory_ids)))
            .values(last_used_at=at, updated_at=Memory.updated_at)
            .execution_options(synchronize_session=False)
        )
        await self.session.execute(statement)

    async def set_embedding(
        self, user_id: UUID, memory_id: UUID, content: str, embedding: Sequence[float], model: str
    ) -> bool:
        statement = (
            update(Memory)
            .where(Memory.id == memory_id, Memory.user_id == user_id, Memory.content == content)
            .values(embedding=list(embedding), model=model, updated_at=Memory.updated_at)
            .returning(Memory.id)
            .execution_options(synchronize_session=False)
        )
        return await self.session.scalar(statement) is not None

    async def has_origin(self, user_id: UUID, source: str, source_ref: str) -> bool:
        statement = (
            select(Memory.id)
            .where(Memory.user_id == user_id, Memory.source == source, Memory.source_ref == source_ref)
            .limit(1)
        )
        return await self.session.scalar(statement) is not None

    async def memory_enabled(self, user_id: UUID) -> bool:
        statement = select(UserPreference.memory_enabled).where(UserPreference.user_id == user_id)
        value = await self.session.scalar(statement)
        return True if value is None else bool(value)
