import hashlib
from collections.abc import Awaitable, Callable
from typing import Final
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.llm.models import CallContext, LlmTask, LlmUsage
from motionile.modules.credits import UsageEntry, UsageRecord, record_usage
from motionile.modules.knowledge.ports import Transaction

KEY_PREFIX: Final = "knowledge:"

type UsageRecorder = Callable[[AsyncSession, UsageEntry], Awaitable[UUID]]


def usage_key(call_key: str) -> str:
    return KEY_PREFIX + hashlib.sha256(call_key.encode("utf-8")).hexdigest()


class RecordedUsageLedger:
    def __init__(self, transaction: Transaction, record: UsageRecorder = record_usage) -> None:
        self._transaction = transaction
        self._record = record

    async def record(self, context: CallContext, task: LlmTask, usage: LlmUsage) -> None:
        del task
        entry = UsageEntry(
            user_id=context.user_id,
            stage=context.stage,
            provider=usage.provider,
            key=usage_key(context.call_key),
            model=usage.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_micros_usd=usage.cost_micros_usd,
            job_id=context.job_id,
        )
        async with self._transaction() as session:
            await self._record(session, entry)

    async def tokens_used(self, job_id: UUID) -> int:
        statement = select(func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0)).where(
            UsageRecord.job_id == job_id
        )
        async with self._transaction() as session:
            return int(await session.scalar(statement) or 0)
