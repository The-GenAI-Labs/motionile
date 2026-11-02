import hashlib
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import Settings
from motionile.core.resources import Resources
from motionile.engine.ai.guardrails import ActivePromptSource, InputGuard
from motionile.engine.ai.llm.config import LlmClientConfig, ProviderKeys
from motionile.engine.ai.llm.embeddings import EmbedderConfig, FakeEmbedder, LiteLlmEmbedder
from motionile.engine.ai.llm.factory import FakeLlmConfig, build_llm_client
from motionile.engine.ai.llm.models import (
    CallContext,
    Embedder,
    LlmClient,
    LlmTask,
    LlmUsage,
    RoutingConfig,
    Tracer,
    UsageLedger,
)
from motionile.engine.ai.llm.routing import parse_routing
from motionile.engine.ai.llm.traced_embedder import TracedEmbedder
from motionile.engine.ai.llm.tracing import LangfuseConfig, LangfuseTracer, NoopTracer, create_langfuse_client
from motionile.modules.credits import UsageEntry, record_usage
from motionile.modules.platform import PlatformService, SettingValue
from motionile.modules.prompts import build_prompt_store
from motionile.modules.skills.scanner import SkillScanner

SERVER_ROOT: Final = Path(__file__).resolve().parents[4]
FIXTURES_RELATIVE: Final = Path("tests") / "fixtures" / "llm"
KEY_PREFIX: Final = "llm:"
LEDGER_KEY: Final = "skills.usage_ledger"
LLM_KEY: Final = "skills.llm"
TRACER_KEY: Final = "skills.tracer"
EMBEDDER_KEY: Final = "skills.scan_embedder"
PROMPTS_KEY: Final = "skills.prompts"
SCANNER_KEY: Final = "skills.scanner"

type SettingRead = Callable[[str], Awaitable[SettingValue]]
type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]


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


def usage_key(call_key: str) -> str:
    return KEY_PREFIX + hashlib.sha256(call_key.encode("utf-8")).hexdigest()


class RecordedUsageLedger:
    def __init__(self, transaction: Transaction) -> None:
        self._transaction = transaction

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
            await record_usage(session, entry)

    async def tokens_used(self, job_id: UUID) -> int:
        del job_id
        return 0


def fixtures_directory(settings: Settings) -> Path:
    return settings.ai.fixtures_directory or SERVER_ROOT / FIXTURES_RELATIVE


def settings_read_for(resources: Resources) -> SettingRead:
    async def read(key: str) -> SettingValue:
        async with resources.database.session() as session:
            return await PlatformService(session, resources.redis_store).setting_value(key)

    return read


def tracer_for(resources: Resources) -> Tracer:
    def build() -> Tracer:
        ai = resources.settings.ai
        if ai.langfuse_public_key is None or ai.langfuse_secret_key is None:
            return NoopTracer()
        return LangfuseTracer(
            create_langfuse_client(
                LangfuseConfig(
                    public_key=ai.langfuse_public_key,
                    secret_key=ai.langfuse_secret_key,
                    host=ai.langfuse_host,
                    environment=resources.settings.app.env.value,
                )
            )
        )

    return resources.shared_instance(TRACER_KEY, build)


def usage_ledger_for(resources: Resources) -> UsageLedger:
    return resources.shared_instance(LEDGER_KEY, lambda: RecordedUsageLedger(resources.database.transaction))


def llm_client_for(resources: Resources) -> LlmClient:
    def build() -> LlmClient:
        settings = resources.settings
        read = settings_read_for(resources)
        use_fake = settings.is_fake_providers
        return build_llm_client(
            use_fake=use_fake,
            routing=SettingsRoutingProvider(read),
            ledger=usage_ledger_for(resources),
            budget=SettingsBudgetProvider(read),
            tracer=tracer_for(resources),
            config=LlmClientConfig(
                keys=ProviderKeys(anthropic=settings.ai.anthropic_api_key, openai=settings.openai.api_key)
            ),
            fake=FakeLlmConfig(fixtures_root=fixtures_directory(settings)) if use_fake else None,
        )

    return resources.shared_instance(LLM_KEY, build)


def scan_embedder_for(resources: Resources) -> Embedder:
    def build() -> Embedder:
        settings = resources.settings
        ai = settings.ai
        ledger = usage_ledger_for(resources)
        if settings.is_fake_providers:
            inner: Embedder = FakeEmbedder(dimensions=ai.embedding_dimensions, ledger=ledger)
        else:
            keys = ProviderKeys(anthropic=ai.anthropic_api_key, openai=settings.openai.api_key)
            inner = LiteLlmEmbedder(EmbedderConfig.with_keys(ai.embedding_model, ai.embedding_dimensions, keys), ledger)
        return TracedEmbedder(inner, tracer_for(resources))

    return resources.shared_instance(EMBEDDER_KEY, build)


def prompts_for(resources: Resources) -> ActivePromptSource:
    return resources.shared_instance(PROMPTS_KEY, lambda: build_prompt_store(resources))


def scanner_for(resources: Resources) -> SkillScanner:
    def build() -> SkillScanner:
        llm = llm_client_for(resources)
        prompts = prompts_for(resources)
        return SkillScanner(llm, prompts, InputGuard(llm, prompts), scan_embedder_for(resources))

    return resources.shared_instance(SCANNER_KEY, build)
