import hashlib
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Final, Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.articles import ArticleGenerator
from motionile.engine.ai.captions import CaptionGenerator
from motionile.engine.ai.guardrails import InputGuard
from motionile.engine.ai.llm.models import CallContext, LlmClient, LlmTask, LlmUsage, RoutingConfig, UsageLedger
from motionile.engine.ai.llm.routing import parse_routing
from motionile.engine.ai.ports import PromptStore
from motionile.modules.credits import UsageEntry, UsageRecord, record_usage
from motionile.modules.platform import SettingValue

KEY_PREFIX: Final = "post:"

type SettingRead = Callable[[str], Awaitable[SettingValue]]
type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type ClientBuilder = Callable[[UsageLedger], LlmClient]
type TokenCounter = Callable[[AsyncSession, UUID], Awaitable[int]]


class PostEngine(Protocol):
    def captions(self, publication_id: UUID | None) -> CaptionGenerator: ...

    def articles(self, publication_id: UUID | None) -> ArticleGenerator: ...


class SettingsRoutingProvider:
    def __init__(self, read: SettingRead) -> None:
        self._read = read

    async def routing(self) -> RoutingConfig:
        value = await self._read("ai.model_routing")
        if not isinstance(value, str):
            raise TypeError("setting ai.model_routing is not a string")
        return parse_routing(value)


class SettingsBudgetProvider:
    def __init__(self, read: SettingRead) -> None:
        self._read = read

    async def job_token_budget(self) -> int:
        value = await self._read("ai.job_token_budget")
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("setting ai.job_token_budget is not an integer")
        return value


async def post_tokens_used(session: AsyncSession, job_id: UUID) -> int:
    statement = select(func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0)).where(
        UsageRecord.job_id == job_id, UsageRecord.idempotency_key.like(f"{KEY_PREFIX}%")
    )
    return int(await session.scalar(statement) or 0)


def usage_key(call_key: str) -> str:
    return KEY_PREFIX + hashlib.sha256(call_key.encode("utf-8")).hexdigest()


class PostUsageLedger:
    def __init__(self, transaction: Transaction, publication_id: UUID | None, used: TokenCounter | None = None) -> None:
        self._transaction = transaction
        self._publication_id = publication_id
        self._used = used or post_tokens_used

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
            publication_id=self._publication_id,
        )
        async with self._transaction() as session:
            await record_usage(session, entry)

    async def tokens_used(self, job_id: UUID) -> int:
        async with self._transaction() as session:
            return await self._used(session, job_id)


class LlmPostEngine:
    def __init__(self, transaction: Transaction, build_client: ClientBuilder, prompts: PromptStore) -> None:
        self._transaction = transaction
        self._build_client = build_client
        self._prompts = prompts

    def _client(self, publication_id: UUID | None) -> LlmClient:
        return self._build_client(PostUsageLedger(self._transaction, publication_id))

    def captions(self, publication_id: UUID | None) -> CaptionGenerator:
        llm = self._client(publication_id)
        return CaptionGenerator(llm, self._prompts, InputGuard(llm, self._prompts))

    def articles(self, publication_id: UUID | None) -> ArticleGenerator:
        llm = self._client(publication_id)
        return ArticleGenerator(llm, self._prompts, InputGuard(llm, self._prompts))
