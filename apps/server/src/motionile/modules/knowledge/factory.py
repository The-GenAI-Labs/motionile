from typing import Final

from motionile.core.resources import Resources
from motionile.engine.ai.llm.config import ProviderKeys
from motionile.engine.ai.llm.embeddings import EmbedderConfig, FakeEmbedder, LiteLlmEmbedder
from motionile.engine.ai.llm.models import Embedder, Tracer
from motionile.engine.ai.llm.tracing import LangfuseConfig, LangfuseTracer, NoopTracer, create_langfuse_client
from motionile.modules.knowledge.fetch_client import fetch_client_for
from motionile.modules.knowledge.fetcher import PageFetcher, RedisDomainLimiter
from motionile.modules.knowledge.ingest import IngestionRunner
from motionile.modules.knowledge.repository import SqlKnowledgeRepository
from motionile.modules.knowledge.robots import RobotsPolicy
from motionile.modules.knowledge.runtime import PlatformRuntimeSettings
from motionile.modules.knowledge.screening import SafetyKnowledgeScreening, sandboxed_extractor
from motionile.modules.knowledge.search_repository import SqlSearchRepository
from motionile.modules.knowledge.service import EnqueueIngest, KnowledgeService
from motionile.modules.knowledge.usage import RecordedUsageLedger
from motionile.modules.media import assets_for

EMBEDDER_KEY: Final = "knowledge.embedder"
TRACER_KEY: Final = "knowledge.tracer"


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


def embedder_for(resources: Resources) -> Embedder:
    def build() -> Embedder:
        settings = resources.settings
        ai = settings.ai
        ledger = RecordedUsageLedger(resources.database.transaction)
        if settings.is_fake_providers:
            return FakeEmbedder(dimensions=ai.embedding_dimensions, ledger=ledger)
        keys = ProviderKeys(anthropic=ai.anthropic_api_key, openai=settings.openai.api_key)
        return LiteLlmEmbedder(EmbedderConfig.with_keys(ai.embedding_model, ai.embedding_dimensions, keys), ledger)

    return resources.shared_instance(EMBEDDER_KEY, build)


def page_fetcher_for(resources: Resources) -> PageFetcher:
    client = fetch_client_for(resources)
    user_agent = resources.settings.knowledge.user_agent
    return PageFetcher(
        client,
        RobotsPolicy(client, resources.redis_store, user_agent),
        RedisDomainLimiter(resources.rate_limiter),
        user_agent,
    )


def ingestion_runner_for(resources: Resources) -> IngestionRunner:
    return IngestionRunner(
        transaction=resources.database.transaction,
        store_factory=SqlKnowledgeRepository,
        assets=assets_for(resources),
        fetcher=page_fetcher_for(resources),
        embedder=embedder_for(resources),
        tracer=tracer_for(resources),
        runtime=PlatformRuntimeSettings(resources.redis_store),
        clock=resources.clock,
        screening=SafetyKnowledgeScreening(resources),
        extract=sandboxed_extractor(resources.settings),
    )


def build_knowledge_service(resources: Resources, enqueue: EnqueueIngest) -> KnowledgeService:
    return KnowledgeService(
        transaction=resources.database.transaction,
        store_factory=SqlKnowledgeRepository,
        search_factory=SqlSearchRepository,
        assets=assets_for(resources),
        runtime=PlatformRuntimeSettings(resources.redis_store),
        runner=ingestion_runner_for(resources),
        enqueue=enqueue,
        clock=resources.clock,
        screening=SafetyKnowledgeScreening(resources),
        allow_http=resources.settings.knowledge.allow_private_fetch_for_tests,
    )
