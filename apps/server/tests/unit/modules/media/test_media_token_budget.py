from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.llm.config import StaticBudget
from motionile.engine.ai.llm.models import BudgetExceededError, CallContext
from motionile.engine.ai.llm.usage import BudgetGuard
from motionile.modules.media.media_store_adapter import MediaLlmLedger

JOB = UUID("0199eb00-0000-7000-8000-0000000000b1")


class Counter:
    def __init__(self, used: int) -> None:
        self.used = used
        self.asked: list[UUID] = []
        self.sessions = 0

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession]:
        self.sessions += 1
        yield AsyncSession()

    async def __call__(self, session: AsyncSession, job_id: UUID) -> int:
        assert isinstance(session, AsyncSession)
        self.asked.append(job_id)
        return self.used


def media_context(job_id: UUID | None) -> CallContext:
    return CallContext(user_id=uuid4(), job_id=job_id, stage="media", call_key="media:scene-1:hero:screen")


async def test_the_media_ledger_reports_every_token_the_job_already_used() -> None:
    counter = Counter(12_345)
    ledger = MediaLlmLedger(counter.transaction, counter)
    assert await ledger.tokens_used(JOB) == 12_345
    assert counter.asked == [JOB]
    assert counter.sessions == 1


async def test_a_media_call_that_would_pass_the_job_budget_is_refused() -> None:
    counter = Counter(9_900)
    guard = BudgetGuard(MediaLlmLedger(counter.transaction, counter), StaticBudget(10_000))
    await guard.ensure(media_context(JOB), input_tokens=50, max_output_tokens=50)
    with pytest.raises(BudgetExceededError):
        await guard.ensure(media_context(JOB), input_tokens=100, max_output_tokens=50)


async def test_media_calls_outside_a_job_are_not_budgeted() -> None:
    counter = Counter(10**9)
    guard = BudgetGuard(MediaLlmLedger(counter.transaction, counter), StaticBudget(10))
    await guard.ensure(media_context(None), input_tokens=1_000, max_output_tokens=1_000)
    assert counter.asked == []
