from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from typing import Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.ports import SkillUse, SourceUse
from motionile.modules.generation.context_repository import SqlJobContextWriter

logger = structlog.get_logger(__name__)

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class ContextWriter(Protocol):
    async def replace(
        self, job_id: UUID, memories: Sequence[UUID], sources: Sequence[SourceUse], skills: Sequence[SkillUse]
    ) -> bool: ...


type WriterFactory = Callable[[AsyncSession], ContextWriter]


class SqlJobContextRecorder:
    def __init__(self, transaction: Transaction, writer_factory: WriterFactory = SqlJobContextWriter) -> None:
        self._transaction = transaction
        self._writer_factory = writer_factory

    async def record(
        self, job_id: UUID, *, memories: Sequence[UUID], sources: Sequence[SourceUse], skills: Sequence[SkillUse]
    ) -> None:
        async with self._transaction() as session:
            recorded = await self._writer_factory(session).replace(job_id, memories, sources, skills)
        if not recorded:
            logger.warning("generation.context_record_skipped", job_id=str(job_id))
