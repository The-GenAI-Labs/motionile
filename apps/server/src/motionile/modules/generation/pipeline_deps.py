from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.engine.ai.graphs.deps import MediaPipelineConfig, PipelineConfig, PipelineDependencies
from motionile.engine.ai.graphs.errors import PipelineError
from motionile.engine.ai.guardrails import InputGuard, OutputGuard
from motionile.engine.ai.llm.models import LlmClient
from motionile.engine.ai.ports import ActivePrompt, ContextProvider, PromptStore
from motionile.engine.ai.prompts.canary import OutputScanner
from motionile.engine.ai.references import (
    KnowledgeContextConfig,
    KnowledgeContextProvider,
    MemoryContextConfig,
    MemoryContextProvider,
    WebSearchContextProvider,
)
from motionile.engine.ai.search.decide import SearchNeedClassifier
from motionile.engine.ai.skills import LibrarySkillRouter
from motionile.engine.media.resolve import MediaResolver
from motionile.modules.brand import brand_service_for
from motionile.modules.generation.brand_adapter import ServiceBrandLookup
from motionile.modules.generation.check_gateway import StorageCheckGateway
from motionile.modules.generation.context_recorder import SqlJobContextRecorder
from motionile.modules.generation.factory import (
    embedder_for,
    generation_service_for,
    job_events_for,
    llm_client_for,
    prompt_store_for,
    tracer_for,
)
from motionile.modules.generation.knowledge_retriever import KnowledgeRetrieverAdapter
from motionile.modules.generation.library_policy import CuratedAssetCatalog, RenderCaps, library_policy
from motionile.modules.generation.media_adapter import PipelineSceneMedia, SceneMediaServicePort
from motionile.modules.generation.memory_recall import MemoryRecallAdapter
from motionile.modules.generation.narrator import MediaNarrator
from motionile.modules.generation.pipeline_repository import SqlPipelineRepository
from motionile.modules.generation.pipeline_store import SqlPipelineStore
from motionile.modules.generation.render_gateway import MediaRenderGateway
from motionile.modules.generation.render_queue_checker import RenderQueueChecker
from motionile.modules.generation.runtime_settings import PlatformSettingsReader, RuntimeSettings
from motionile.modules.generation.safety_adapter import ReferenceScreen, ScreenedUserSkills
from motionile.modules.generation.search_wiring import search_provider_for
from motionile.modules.generation.skill_ports import PinnedSkillResolver
from motionile.modules.generation.web_gateway import WebSearchAdapter, WebSearchDeps
from motionile.modules.knowledge import knowledge_service_for
from motionile.modules.media import (
    defer_composition_check,
    job_resolver_for,
    media_service_for,
    render_events_for,
    scene_media_service_for,
)
from motionile.modules.memory import memory_service_for
from motionile.modules.prompts import PromptNotActiveError
from motionile.modules.runtime_assets import runtime_asset_catalog_for
from motionile.modules.safety import SafetyService, safety_service_for
from motionile.modules.skills import build_skill_catalog, build_user_skill_catalog
from motionile.modules.voices import VoiceLookupImpl

SECONDS_PER_MINUTE: Final = 60
PROMPT_NOT_ACTIVE: Final = "prompt_not_active"


class PipelinePromptStore:
    def __init__(self, inner: PromptStore) -> None:
        self._inner = inner

    async def active(self, key: str) -> ActivePrompt:
        try:
            return await self._inner.active(key)
        except PromptNotActiveError as error:
            raise PipelineError(
                PROMPT_NOT_ACTIVE, "The video service is not ready yet. Please try again later."
            ) from error

    async def all_active(self) -> list[ActivePrompt]:
        return await self._inner.all_active()


async def pipeline_config(session: AsyncSession, resources: Resources) -> PipelineConfig:
    reader = PlatformSettingsReader(resources.redis_store)
    runtime = RuntimeSettings(reader)
    review_enabled = await reader.value(session, "ai.visual_review_enabled")
    stage_timeout = await runtime.stage_timeout(session)
    libraries = await library_policy(reader, session, RenderCaps.from_settings(resources.settings.render))
    return PipelineConfig(
        max_repairs=await runtime.integer(session, "ai.max_repairs"),
        scene_concurrency=await runtime.integer(session, "ai.scene_concurrency"),
        skill_token_budget=await runtime.integer(session, "ai.skill_token_budget"),
        limits=await runtime.storyboard_limits(session),
        visual_review_enabled=review_enabled is True,
        render_timeout_seconds=stage_timeout.total_seconds(),
        approval_timeout_hours=await runtime.integer(session, "ai.approval_timeout_hours"),
        max_duration_ms=resources.settings.render.max_duration_ms,
        media=MediaPipelineConfig(
            enabled=await runtime.boolean(session, "media.enabled"),
            max_requests_per_job=await runtime.integer(session, "media.max_requests_per_job"),
            render_fps=resources.settings.render.fps,
        ),
        runtime_one_two=libraries.enabled,
        budgets=libraries.budgets,
    )


async def job_owner(resources: Resources, job_id: UUID) -> UUID | None:
    async with resources.database.transaction() as session:
        job = await SqlPipelineRepository(session).get_for_pipeline(job_id)
    return job.user_id if job is not None else None


def scene_media_for(resources: Resources) -> PipelineSceneMedia:
    async def build_resolver(remaining: int) -> MediaResolver:
        return await job_resolver_for(resources, remaining_images=remaining)

    service = SceneMediaServicePort(scene_media_service_for(resources))
    return PipelineSceneMedia(resources.database.transaction, service, build_resolver)


async def context_providers(
    resources: Resources, llm: LlmClient, prompts: PipelinePromptStore, screen: ReferenceScreen | None = None
) -> list[ContextProvider]:
    transaction = resources.database.transaction
    runtime = RuntimeSettings(PlatformSettingsReader(resources.redis_store))
    async with transaction() as session:
        memory = MemoryContextConfig(
            token_budget=await runtime.integer(session, "memory.recall_token_budget"),
            limit=await runtime.integer(session, "memory.recall_limit"),
        )
        knowledge = KnowledgeContextConfig(
            token_budget=await runtime.integer(session, "rag.token_budget"),
            top_k=await runtime.integer(session, "rag.top_k"),
            rerank=await runtime.boolean(session, "rag.rerank_enabled"),
        )
    pages = knowledge_service_for(resources)
    gateway = WebSearchAdapter(
        WebSearchDeps(
            provider=search_provider_for(resources),
            pages=pages,
            runtime=runtime,
            transaction=transaction,
            tracer=tracer_for(resources),
        )
    )
    return [
        MemoryContextProvider(MemoryRecallAdapter(transaction, memory_service_for(resources), screen), memory),
        WebSearchContextProvider(gateway, SearchNeedClassifier(llm, prompts)),
        KnowledgeContextProvider(
            KnowledgeRetrieverAdapter(transaction, pages, screen=screen), embedder_for(resources), knowledge
        ),
    ]


async def build_dependencies(resources: Resources, job_id: UUID) -> PipelineDependencies:
    settings = resources.settings
    transaction = resources.database.transaction
    llm = llm_client_for(resources)
    prompts = PipelinePromptStore(prompt_store_for(resources))
    media = media_service_for(resources)
    voices = VoiceLookupImpl()
    embedder = embedder_for(resources)
    safety: SafetyService = safety_service_for(None, resources)
    screen = ReferenceScreen(safety)
    system_catalog = build_skill_catalog(resources)
    user_catalog = ScreenedUserSkills(build_user_skill_catalog(resources), safety)
    pins = PinnedSkillResolver(transaction, build_user_skill_catalog(resources), system_catalog)
    async with transaction() as session:
        config = await pipeline_config(session, resources)
    gateway = StorageCheckGateway(
        resources.storage,
        defer_composition_check,
        timeout_seconds=float(config.render_timeout_seconds),
    )
    return PipelineDependencies(
        store=SqlPipelineStore(
            transaction, generation_service_for(resources), job_events_for(resources), resources.clock
        ),
        narrator=MediaNarrator(transaction, resources.database.session, media, voices),
        checker=RenderQueueChecker(job_id, gateway, await job_owner(resources, job_id)),
        renders=MediaRenderGateway(
            transaction, media, render_events_for(resources), voices, default_fps=settings.render.fps
        ),
        prompts=prompts,
        skill_router=LibrarySkillRouter(system_catalog, embedder, llm, prompts, user_skills=user_catalog, pins=pins),
        catalog=system_catalog,
        llm=llm,
        input_guard=InputGuard(llm, prompts, screen=safety),
        output_guard=OutputGuard(llm, prompts, OutputScanner(await prompts.all_active(), ())),
        providers=await context_providers(resources, llm, prompts, screen),
        user_skills=user_catalog,
        pinned_skills=pins,
        retriever=KnowledgeRetrieverAdapter(transaction, knowledge_service_for(resources), screen=screen),
        memory=MemoryRecallAdapter(transaction, memory_service_for(resources), screen),
        recorder=SqlJobContextRecorder(transaction),
        config=config,
        safety=safety,
        brand=ServiceBrandLookup(brand_service_for(resources)),
        media=scene_media_for(resources),
        runtime_assets=CuratedAssetCatalog(runtime_asset_catalog_for(resources)),
    )
