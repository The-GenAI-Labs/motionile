from motionile.core.resources import Resources
from motionile.engine.ai.llm.config import LlmClientConfig, ProviderKeys
from motionile.engine.ai.llm.factory import FakeLlmConfig, build_llm_client
from motionile.engine.ai.llm.models import LlmClient, UsageLedger
from motionile.modules.brand import brand_service_for
from motionile.modules.generation import (
    ai_fixtures_directory,
    generation_service_for,
    prompt_store_for,
    settings_read_for,
    tracer_for,
)
from motionile.modules.knowledge import knowledge_service_for
from motionile.modules.publishing.captions_llm import LlmPostEngine, SettingsBudgetProvider, SettingsRoutingProvider
from motionile.modules.publishing.captions_material import GenerationMaterialSource, JobBrandCopy
from motionile.modules.publishing.captions_service import ArticleService, CaptionService, PostDeps, RepositoryOwnership
from motionile.modules.publishing.job_catalog import GenerationJobCatalog
from motionile.modules.publishing.publication_repository import SqlPublicationRepository
from motionile.modules.publishing.repository import SqlPublishingRepository

DEPS_KEY = "publishing.post_deps"
ENGINE_KEY = "publishing.post_engine"


def post_engine_for(resources: Resources) -> LlmPostEngine:
    def build() -> LlmPostEngine:
        settings = resources.settings
        read = settings_read_for(resources)
        use_fake = settings.is_fake_providers
        keys = ProviderKeys(anthropic=settings.ai.anthropic_api_key, openai=settings.openai.api_key)

        def client_for(ledger: UsageLedger) -> LlmClient:
            return build_llm_client(
                use_fake=use_fake,
                routing=SettingsRoutingProvider(read),
                ledger=ledger,
                budget=SettingsBudgetProvider(read),
                tracer=tracer_for(resources),
                config=LlmClientConfig(keys=keys),
                fake=FakeLlmConfig(fixtures_root=ai_fixtures_directory(settings)) if use_fake else None,
            )

        return LlmPostEngine(resources.database.transaction, client_for, prompt_store_for(resources))

    return resources.shared_instance(ENGINE_KEY, build)


def post_deps_for(resources: Resources) -> PostDeps:
    def build() -> PostDeps:
        generation = generation_service_for(resources)
        return PostDeps(
            transaction=resources.database.transaction,
            store_factory=SqlPublishingRepository,
            materials=GenerationMaterialSource(
                GenerationJobCatalog(generation), generation, knowledge_service_for(resources)
            ),
            engine=post_engine_for(resources),
            publications=RepositoryOwnership(SqlPublicationRepository),
            brands=JobBrandCopy(GenerationJobCatalog(generation), brand_service_for(resources)),
        )

    return resources.shared_instance(DEPS_KEY, build)


def caption_service_for(resources: Resources) -> CaptionService:
    return CaptionService(post_deps_for(resources))


def article_service_for(resources: Resources) -> ArticleService:
    return ArticleService(post_deps_for(resources))
