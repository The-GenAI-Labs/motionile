import asyncio
import hashlib
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.config import AppEnv, Settings
from motionile.core.http.safe_client import SafeHttpClient
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.engine.ai.guardrails import InputGuard, PolicyCode
from motionile.engine.ai.llm.config import LlmClientConfig, ProviderKeys
from motionile.engine.ai.llm.factory import FakeLlmConfig, build_llm_client
from motionile.engine.ai.llm.models import (
    CallContext,
    LlmClient,
    LlmError,
    LlmTask,
    LlmUsage,
    RoutingConfig,
    Tracer,
)
from motionile.engine.ai.llm.routing import parse_routing
from motionile.engine.ai.llm.tracing import LangfuseConfig, LangfuseTracer, NoopTracer, create_langfuse_client
from motionile.engine.safety import (
    ChildSafetyScanner,
    InjectionClassifier,
    MalwareScanner,
    ModerationScores,
    Moderator,
    TextSubject,
)
from motionile.engine.safety.child_safety import (
    HIVE_HOST,
    FakeChildSafetyScanner,
    HiveConfig,
    HiveCsamScanner,
    UnconfiguredChildSafetyScanner,
)
from motionile.engine.safety.injection import (
    FakeInjectionClassifier,
    ModelLoadError,
    PromptGuardClassifier,
    PromptGuardConfig,
)
from motionile.engine.safety.malware import ClamdClient, FakeMalwareScanner, UnconfiguredMalwareScanner
from motionile.engine.safety.moderation import FakeModerator, OpenAiModerationConfig, OpenAiModerator
from motionile.modules.audit import record
from motionile.modules.credits import UsageEntry, record_usage
from motionile.modules.platform import PlatformService
from motionile.modules.prompts import build_prompt_store
from motionile.modules.safety.admin_service import SafetyAdmin, SafetyAdminDeps
from motionile.modules.safety.hive_inbox import RedisHiveInbox
from motionile.modules.safety.ports import (
    CheckUsage,
    ProviderInfo,
    SafetyScanners,
    ScoredWindows,
    StoredSetting,
)
from motionile.modules.safety.quarantine import LegalHoldVault, evidence_writer_for
from motionile.modules.safety.repository import SqlSafetyRepository
from motionile.modules.safety.service import SafetyDeps, SafetyService
from motionile.modules.safety.thresholds import RuntimePolicySource
from motionile.modules.users import UsersService

SCANNERS_KEY: Final = "safety.scanners"
TRACER_KEY: Final = "safety.tracer"
VAULT_KEY: Final = "safety.vault"
HIVE_INBOX_KEY: Final = "safety.hive_inbox"
HIVE_CLIENT_NAME: Final = "hive"
HIVE_CALLBACK_PATH: Final = "/v1/webhooks/safety/hive"
SERVER_ROOT: Final = Path(__file__).resolve().parents[4]
LLM_FIXTURES: Final = Path("tests") / "fixtures" / "llm"
JUDGE_STAGE: Final = "safety_injection"
JUDGE_MAX_CHARS: Final = 8_000
INJECTION_CODES: Final = frozenset({PolicyCode.PROMPT_INJECTION, PolicyCode.PROMPT_EXTRACTION})
SUSPENSION_REASON: Final = "child_safety_match"
LOAD_RETRY: Final = timedelta(minutes=5)
CLAMAV_PROVIDER: Final = "clamav"
FAKE_PROVIDER: Final = "fake"
NONE_PROVIDER: Final = "none"

logger = structlog.get_logger(__name__)


class UnavailableModerator:
    def __init__(self, name: str, model: str) -> None:
        self._name = name
        self._model = model

    @property
    def name(self) -> str:
        return self._name

    async def moderate_texts(self, texts: Sequence[str]) -> list[ModerationScores]:
        return [ModerationScores.unavailable(self._model) for _ in texts]

    async def moderate_image(self, data: bytes, media_type: str, caption: str | None) -> ModerationScores:
        del data, media_type, caption
        return ModerationScores.unavailable(self._model)


class LocalInjectionRunner:
    def __init__(self, load: Callable[[str], InjectionClassifier], clock: Clock) -> None:
        self._load = load
        self._clock = clock
        self._classifiers: dict[str, InjectionClassifier] = {}
        self._failed_at: dict[str, datetime] = {}
        self._loading = asyncio.Lock()
        self._running = asyncio.Lock()

    async def classifier(self, model_id: str) -> InjectionClassifier | None:
        loaded = self._classifiers.get(model_id)
        if loaded is not None:
            return loaded
        async with self._loading:
            loaded = self._classifiers.get(model_id)
            if loaded is not None:
                return loaded
            failed_at = self._failed_at.get(model_id)
            if failed_at is not None and self._clock.now() - failed_at < LOAD_RETRY:
                return None
            try:
                loaded = await asyncio.to_thread(self._load, model_id)
            except ModelLoadError as error:
                logger.error("safety.injection_model_unavailable", model=model_id, reason=error.reason)
                self._failed_at[model_id] = self._clock.now()
                return None
            self._classifiers[model_id] = loaded
            return loaded

    async def score(self, model_id: str, windows: Sequence[str]) -> ScoredWindows | None:
        classifier = await self.classifier(model_id)
        if classifier is None:
            return None
        if not windows:
            return ScoredWindows(classifier.model_id, ())
        async with self._running:
            try:
                scores = await asyncio.to_thread(classifier.score, list(windows))
            except Exception:
                logger.exception("safety.injection_scoring_failed", model=model_id)
                return None
        return ScoredWindows(classifier.model_id, tuple(scores))


class GuardJudge:
    def __init__(self, guard: InputGuard) -> None:
        self._guard = guard

    async def judge(self, subject: TextSubject, text: str) -> bool | None:
        if subject.user_id is None:
            return None
        context = CallContext(subject.user_id, subject.job_id, JUDGE_STAGE, f"safety-judge:{new_id()}")
        try:
            decision = await self._guard.decide(text[:JUDGE_MAX_CHARS], context, "instructions")
        except LlmError as error:
            logger.warning("safety.injection_judge_unavailable", code=error.code.value)
            return None
        return decision.verdict == "refuse" and decision.code in INJECTION_CODES


class SettingsRouting:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def routing(self) -> RoutingConfig:
        value = await read_setting(self._resources, "ai.model_routing")
        if not isinstance(value, str):
            raise TypeError("setting ai.model_routing is not a string")
        return parse_routing(value)


class SettingsBudget:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def job_token_budget(self) -> int:
        value = await read_setting(self._resources, "ai.job_token_budget")
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("setting ai.job_token_budget is not an integer")
        return value


def usage_key(call_key: str) -> str:
    return "llm:" + hashlib.sha256(call_key.encode("utf-8")).hexdigest()


class JudgeUsageLedger:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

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
        async with self._resources.database.transaction() as session:
            await record_usage(session, entry)

    async def tokens_used(self, job_id: UUID) -> int:
        del job_id
        return 0


class CreditsUsageSink:
    async def record(self, session: AsyncSession, usage: CheckUsage) -> None:
        await record_usage(
            session,
            UsageEntry(
                user_id=usage.user_id,
                stage="moderation",
                provider=usage.provider,
                key=usage.key,
                model=usage.model,
                job_id=usage.job_id,
            ),
        )


class UsersSuspender:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def suspend(self, session: AsyncSession, user_id: UUID) -> bool:
        return await UsersService(session, self._resources).suspend(
            user_id, actor_user_id=None, reason=SUSPENSION_REASON
        )


class PlatformSafetySettings:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def values(self, session: AsyncSession, keys: Sequence[str]) -> dict[str, StoredSetting]:
        wanted = set(keys)
        settings = await PlatformService(session, self._resources.redis_store).settings()
        return {item.key: StoredSetting(item.value, item.version) for item in settings if item.key in wanted}

    async def update(self, session: AsyncSession, key: str, value: object, version: int, actor_id: UUID) -> int:
        service = PlatformService(session, self._resources.redis_store)
        return (await service.update_setting(key, value, version, actor_id)).version


async def read_setting(resources: Resources, key: str) -> object:
    async with resources.database.session() as session:
        return await PlatformService(session, resources.redis_store).setting_value(key)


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


def judge_llm(resources: Resources) -> LlmClient:
    settings = resources.settings
    use_fake = settings.is_fake_providers
    return build_llm_client(
        use_fake=use_fake,
        routing=SettingsRouting(resources),
        ledger=JudgeUsageLedger(resources),
        budget=SettingsBudget(resources),
        tracer=tracer_for(resources),
        config=LlmClientConfig(
            keys=ProviderKeys(anthropic=settings.ai.anthropic_api_key, openai=settings.openai.api_key)
        ),
        fake=FakeLlmConfig(fixtures_root=settings.ai.fixtures_directory or SERVER_ROOT / LLM_FIXTURES)
        if use_fake
        else None,
    )


def moderator_for(resources: Resources) -> Moderator:
    settings = resources.settings
    safety = settings.safety
    if settings.is_fake_providers or safety.moderation_provider == "fake":
        return FakeModerator()
    api_key = settings.openai.api_key
    if api_key is None:
        return UnavailableModerator("openai", safety.moderation_model)
    config = OpenAiModerationConfig(
        api_key=api_key, model=safety.moderation_model, base_url=settings.openai.api_base_url
    )
    return OpenAiModerator(resources.provider_clients["openai"], config)


def injection_loader(settings: Settings) -> Callable[[str], InjectionClassifier]:
    if settings.is_fake_providers:
        return lambda _model_id: FakeInjectionClassifier()
    safety = settings.safety

    def load(model_id: str) -> InjectionClassifier:
        config = PromptGuardConfig(root=safety.injection_model_dir, model_id=model_id, threads=safety.injection_threads)
        return PromptGuardClassifier.load(config)

    return load


def hive_inbox_for(resources: Resources) -> RedisHiveInbox:
    return resources.shared_instance(HIVE_INBOX_KEY, lambda: RedisHiveInbox(resources.redis_store))


def hive_callback_base_url(settings: Settings) -> str:
    return settings.auth.api_origin.rstrip("/") + HIVE_CALLBACK_PATH


def hive_scanner_for(resources: Resources) -> ChildSafetyScanner:
    safety = resources.settings.safety
    if safety.hive_csam_key is None or safety.hive_callback_secret is None:
        logger.error("safety.hive_not_configured")
        return UnconfiguredChildSafetyScanner("hive")
    if HIVE_CLIENT_NAME not in resources.provider_clients:
        resources.provider_clients[HIVE_CLIENT_NAME] = SafeHttpClient(
            resources.settings.outbound_http, allowed_hosts=(HIVE_HOST,)
        )
    http = resources.provider_clients[HIVE_CLIENT_NAME]
    config = HiveConfig(
        api_key=safety.hive_csam_key,
        callback_secret=safety.hive_callback_secret,
        callback_base_url=hive_callback_base_url(resources.settings),
    )
    return HiveCsamScanner(config, http, hive_inbox_for(resources))


def child_safety_scanner_for(resources: Resources) -> ChildSafetyScanner:
    settings = resources.settings
    provider = settings.safety.child_safety_provider
    if settings.is_fake_providers or provider == "fake":
        return FakeChildSafetyScanner()
    if provider == "hive":
        return hive_scanner_for(resources)
    return UnconfiguredChildSafetyScanner(provider)


def malware_scanner_for(settings: Settings) -> tuple[MalwareScanner, str]:
    safety = settings.safety
    if settings.is_fake_providers:
        return FakeMalwareScanner(), FAKE_PROVIDER
    if safety.clamd_host is None:
        return UnconfiguredMalwareScanner(), NONE_PROVIDER
    return ClamdClient(safety.clamd_host, safety.clamd_port, safety.clamd_timeout_seconds), CLAMAV_PROVIDER


def child_safety_configured(settings: Settings) -> bool:
    return settings.is_fake_providers or settings.safety.child_safety_configured


def scanners_for(resources: Resources) -> SafetyScanners:
    def build() -> SafetyScanners:
        settings = resources.settings
        malware, malware_provider = malware_scanner_for(settings)
        guard = InputGuard(judge_llm(resources), build_prompt_store(resources))
        return SafetyScanners(
            moderator=moderator_for(resources),
            injection=LocalInjectionRunner(injection_loader(settings), resources.clock),
            child_safety=child_safety_scanner_for(resources),
            malware=malware,
            malware_provider=malware_provider,
            judge=GuardJudge(guard),
        )

    return resources.shared_instance(SCANNERS_KEY, build)


def vault_for(resources: Resources) -> LegalHoldVault:
    from motionile.modules.media import legal_hold_key  # noqa: PLC0415

    return resources.shared_instance(
        VAULT_KEY, lambda: LegalHoldVault(evidence_writer_for(resources.storage), legal_hold_key)
    )


def policy_source_for(resources: Resources) -> RuntimePolicySource:
    async def read(key: str) -> object:
        return await read_setting(resources, key)

    settings = resources.settings
    return RuntimePolicySource(
        read, fail_closed_master=settings.safety.fail_closed, production=settings.app.env is AppEnv.PRODUCTION
    )


def safety_deps_for(resources: Resources) -> SafetyDeps:
    return SafetyDeps(
        transaction=resources.database.transaction,
        store=SqlSafetyRepository,
        policy=policy_source_for(resources),
        scanners=scanners_for(resources),
        vault=vault_for(resources),
        suspender=UsersSuspender(resources),
        usage=CreditsUsageSink(),
        tracer=tracer_for(resources),
        publish=resources.events.publish_after_commit,
        clock=resources.clock,
        child_safety_configured=child_safety_configured(resources.settings),
    )


def safety_service_for(session: AsyncSession | None, resources: Resources) -> SafetyService:
    return SafetyService(safety_deps_for(resources), session)


def provider_info(resources: Resources) -> ProviderInfo:
    settings = resources.settings
    scanners = scanners_for(resources)
    return ProviderInfo(
        moderation=scanners.moderator.name,
        moderation_model=settings.safety.moderation_model,
        child_safety=scanners.child_safety.name,
        child_safety_configured=child_safety_configured(settings),
    )


def safety_admin_for(resources: Resources) -> SafetyAdmin:
    return SafetyAdmin(
        SafetyAdminDeps(
            store=SqlSafetyRepository,
            clock=resources.clock,
            publish=resources.events.publish_after_commit,
            audit=record,
            settings=PlatformSafetySettings(resources),
            providers=provider_info(resources),
            production=resources.settings.app.env is AppEnv.PRODUCTION,
        )
    )
