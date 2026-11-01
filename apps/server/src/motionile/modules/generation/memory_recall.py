from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.memory import RecalledMemories
from motionile.engine.ai.ports import JobSnapshot

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class Recaller(Protocol):
    async def recall(  # noqa: PLR0913
        self,
        session: AsyncSession,
        user_id: UUID,
        query: str,
        *,
        topic: str | None = None,
        token_budget: int | None = None,
        limit: int | None = None,
        job_id: UUID | None = None,
    ) -> RecalledMemories: ...


class MemoryRecallAdapter:
    def __init__(self, transaction: Transaction, recaller: Recaller) -> None:
        self._transaction = transaction
        self._recaller = recaller

    async def recall(
        self, job: JobSnapshot, *, query: str, topic: str | None, token_budget: int, limit: int
    ) -> RecalledMemories:
        async with self._transaction() as session:
            return await self._recaller.recall(
                session, job.user_id, query, topic=topic, token_budget=token_budget, limit=limit, job_id=job.id
            )
