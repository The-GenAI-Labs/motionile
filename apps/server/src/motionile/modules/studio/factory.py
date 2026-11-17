import asyncio
import hashlib
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import Final
from uuid import UUID

from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.engine.ai.guardrails import InputGuard
from motionile.engine.ai.llm.config import LlmClientConfig, ProviderKeys
from motionile.engine.ai.llm.factory import FakeLlmConfig, build_llm_client
from motionile.engine.ai.llm.models import CallContext, LlmClient, LlmTask, LlmUsage, RoutingConfig
from motionile.engine.ai.llm.routing import parse_routing
from motionile.engine.ai.studio import AgentTurnRequest, AgentTurnResult, StudioAgent
from motionile.engine.provenance import AiDisclosure
from motionile.engine.render.runtime import RuntimeVersion, load_runtime_bundle
from motionile.engine.studio import AssetCatalog
from motionile.modules.credits import CreditsService, UsageEntry, record_usage
from motionile.modules.generation import (
    ai_fixtures_directory,
    job_admission_for,
    prompt_store_for,
    settings_read_for,
    tracer_for,
)
from motionile.modules.media import (
    StreamSlots,
    build_transcriber,
    content_signer_for,
    ffmpeg_tools,
    named_stream_slots_for,
)
from motionile.modules.studio.adapters import (
    CreditsUsageRecorder,
    FfprobeProber,
    GenerationJobVideos,
    IntegrationsSettlement,
    LedgerCredits,
    MediaUrls,
    RedisAssetQuota,
    SafetyFrameScreen,
    SafetyInstructionScreen,
    SafetyTextScreen,
    SafetyUploadScanner,
)
from motionile.modules.studio.agent_service import StudioAgentService
from motionile.modules.studio.asset_service import StudioAssetService
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.export_service import StudioExportService
from motionile.modules.studio.pipeline import (
    EXPORT_TITLE,
    POSTER_TITLE,
    AssetProcessor,
    AssetScreener,
    ExportRunner,
    SignedVideo,
    WorkerConfig,
)
from motionile.modules.studio.ports import StudioDeps
from motionile.modules.studio.repository import SqlStudioRepository
from motionile.modules.studio.service import StudioService
from motionile.modules.studio.settings import PlatformStudioSettings
from motionile.modules.studio.sweeper import Queues, StudioSweeper, SweepTasks
from motionile.modules.studio.tasks import (
    MAX_ATTEMPTS,
    PROCESS_ASSET_TASK,
    RUN_EXPORT_TASK,
    SCREEN_ASSET_TASK,
    AssetProcessingQueue,
    AssetScreeningQueue,
    ExportTaskQueue,
)

SERVICE_KEY: Final = "studio.service"
EVENTS_KEY: Final = "studio.events"
STREAM_NAMESPACE: Final = "studio.streams"
MAX_STREAMS_PER_USER: Final = 5
USAGE_PREFIX: Final = "studio:"
USAGE_PROVIDER_STAGE: Final = "studio_agent"


def studio_service_for(resources: Resources) -> StudioService:
    def build() -> StudioService:
        settings = resources.settings
        return StudioService(
            StudioDeps(
                transaction=resources.database.transaction,
                store_factory=SqlStudioRepository,
                settings=PlatformStudioSettings(resources.redis_store),
                clock=resources.clock,
                storage=resources.storage,
                urls=MediaUrls(resources),
                url_ttl=timedelta(seconds=settings.media.signed_url_ttl_seconds),
                screen=SafetyTextScreen(resources),
                credits=LedgerCredits(CreditsService(resources.clock, settings.billing)),
                admission=job_admission_for(resources),
                settlement=IntegrationsSettlement(resources),
                new_id=lambda: str(new_id()),
            )
        )

    return resources.shared_instance(SERVICE_KEY, build)


def studio_events_for(resources: Resources) -> StudioEvents:
    return resources.shared_instance(EVENTS_KEY, lambda: StudioEvents(resources.redis_store))


def studio_asset_service_for(resources: Resources) -> StudioAssetService:
    return StudioAssetService(
        studio_service_for(resources),
        scanner=SafetyUploadScanner(resources),
        prober=FfprobeProber(ffmpeg_tools(resources.settings)),
        videos=GenerationJobVideos(resources),
        queue=AssetScreeningQueue(),
        quota=RedisAssetQuota(resources.redis_store, resources.clock),
    )


def studio_export_service_for(resources: Resources) -> StudioExportService:
    return StudioExportService(studio_service_for(resources), ExportTaskQueue(), studio_events_for(resources))


class StudioUsageLedger:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def record(self, context: CallContext, task: LlmTask, usage: LlmUsage) -> None:
        del task
        entry = UsageEntry(
            user_id=context.user_id,
            stage=USAGE_PROVIDER_STAGE,
            provider=usage.provider,
            key=USAGE_PREFIX + hashlib.sha256(context.call_key.encode("utf-8")).hexdigest(),
            model=usage.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_micros_usd=usage.cost_micros_usd,
        )
        async with self._resources.database.transaction() as session:
            await record_usage(session, entry)

    async def tokens_used(self, job_id: UUID) -> int:
        del job_id
        return 0


class SettingsRouting:
    def __init__(self, resources: Resources) -> None:
        self._read = settings_read_for(resources)

    async def routing(self) -> RoutingConfig:
        value = await self._read("ai.model_routing")
        if not isinstance(value, str):
            raise TypeError("setting ai.model_routing is not a string")
        return parse_routing(value)


class TurnBudget:
    async def job_token_budget(self) -> int:
        return 0


class LlmAgentRunner:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    def _client(self) -> LlmClient:
        settings = self._resources.settings
        use_fake = settings.is_fake_providers
        return build_llm_client(
            use_fake=use_fake,
            routing=SettingsRouting(self._resources),
            ledger=StudioUsageLedger(self._resources),
            budget=TurnBudget(),
            tracer=tracer_for(self._resources),
            config=LlmClientConfig(
                keys=ProviderKeys(anthropic=settings.ai.anthropic_api_key, openai=settings.openai.api_key)
            ),
            fake=FakeLlmConfig(fixtures_root=ai_fixtures_directory(settings)) if use_fake else None,
        )

    async def run(self, request: AgentTurnRequest, assets: AssetCatalog) -> AgentTurnResult:
        llm = self._client()
        prompts = prompt_store_for(self._resources)
        agent = StudioAgent(
            llm, prompts, InputGuard(llm, prompts), SettingsRouting(self._resources), assets, lambda: str(new_id())
        )
        return await agent.run(request)


def studio_agent_service_for(resources: Resources) -> StudioAgentService:
    return StudioAgentService(
        studio_service_for(resources), LlmAgentRunner(resources), SafetyInstructionScreen(resources)
    )


def studio_stream_slots_for(resources: Resources) -> StreamSlots:
    return named_stream_slots_for(resources, STREAM_NAMESPACE, MAX_STREAMS_PER_USER)


def worker_config(resources: Resources) -> WorkerConfig:
    render = resources.settings.render
    return WorkerConfig(
        tools=ffmpeg_tools(resources.settings),
        work_root=render.work_directory or Path(tempfile.gettempdir()),
        stage_timeout_seconds=float(render.stage_timeout_seconds),
        export_timeout_seconds=float(render.stage_timeout_seconds) * 4,
        max_attempts=MAX_ATTEMPTS,
    )


def asset_screener_for(resources: Resources) -> AssetScreener:
    return AssetScreener(
        studio_service_for(resources),
        studio_events_for(resources),
        worker_config(resources),
        transcriber=build_transcriber(resources),
        frames=SafetyFrameScreen(resources),
        renditions=GenerationJobVideos(resources),
        usage=CreditsUsageRecorder(),
        processing=AssetProcessingQueue(),
    )


def asset_processor_for(resources: Resources) -> AssetProcessor:
    return AssetProcessor(studio_service_for(resources), studio_events_for(resources), worker_config(resources))


def studio_sweeper_for(resources: Resources) -> StudioSweeper:
    return StudioSweeper(
        studio_service_for(resources),
        studio_events_for(resources),
        Queues(export=ExportTaskQueue(), screen=AssetScreeningQueue(), process=AssetProcessingQueue()),
        SweepTasks(export=RUN_EXPORT_TASK, screen=SCREEN_ASSET_TASK, process=PROCESS_ASSET_TASK),
        stall=timedelta(seconds=resources.settings.render.stall_seconds),
        max_attempts=MAX_ATTEMPTS,
    )


class C2paVideoSigner:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def sign(self, source: Path, target: Path, disclosure: AiDisclosure) -> SignedVideo:
        signer = content_signer_for(self._resources.settings)
        if signer is None:
            raise RuntimeError("content credentials are switched off")
        signed = await signer.sign_video(source, target, title=EXPORT_TITLE, ingredients=(), disclosure=disclosure)
        return SignedVideo(signed.manifest_sha256, signed.trust.value)

    async def sign_poster(self, source: Path, target: Path, disclosure: AiDisclosure) -> None:
        signer = content_signer_for(self._resources.settings)
        if signer is None:
            raise RuntimeError("content credentials are switched off")
        await signer.sign_image(source, target, "image/jpeg", title=POSTER_TITLE, disclosure=disclosure)


async def write_fonts(directory: Path) -> Path:
    bundle = load_runtime_bundle(RuntimeVersion.V1_1)
    await asyncio.to_thread(bundle.write_fonts, directory)
    return directory


def export_runner_for(resources: Resources) -> ExportRunner:
    signer = C2paVideoSigner(resources) if resources.settings.provenance.enabled else None
    return ExportRunner(
        studio_service_for(resources),
        studio_events_for(resources),
        worker_config(resources),
        signer=signer,
        fonts=write_fonts,
    )
