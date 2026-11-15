from motionile.core.config import Settings
from motionile.core.resources import Resources
from motionile.engine.ai.llm.config import ProviderKeys
from motionile.engine.ai.llm.embeddings import EmbedderConfig, FakeEmbedder, LiteLlmEmbedder
from motionile.engine.ai.llm.models import Embedder
from motionile.modules.media import assets_for
from motionile.modules.safety import parse_process_for
from motionile.modules.skills.ai_wiring import scanner_for
from motionile.modules.skills.catalog import DatabaseSkillCatalog
from motionile.modules.skills.packager import SandboxedArchiveInspector
from motionile.modules.skills.purger import DeletedSkillPurger, PurgeDeps
from motionile.modules.skills.repository import SqlSkillRepository
from motionile.modules.skills.review_service import ReviewDeps, SkillReviewService
from motionile.modules.skills.runtime import PlatformSkillSettings
from motionile.modules.skills.scan_runner import ScanDeps, SkillScanRunner
from motionile.modules.skills.screening import SafetySkillScreen
from motionile.modules.skills.seed import SkillSeeder
from motionile.modules.skills.service import SkillsService
from motionile.modules.skills.usage import LoggedUsageLedger
from motionile.modules.skills.user_catalog import UserSkillCatalog
from motionile.modules.skills.user_repository import SqlUserSkillRepository
from motionile.modules.skills.user_service import EnqueueScan, UserSkillDeps, UserSkillsService


def build_embedder(settings: Settings) -> Embedder:
    ai = settings.ai
    if settings.is_fake_providers:
        return FakeEmbedder(dimensions=ai.embedding_dimensions)
    keys = ProviderKeys(anthropic=ai.anthropic_api_key, openai=settings.openai.api_key)
    config = EmbedderConfig.with_keys(ai.embedding_model, ai.embedding_dimensions, keys)
    return LiteLlmEmbedder(config, LoggedUsageLedger())


def build_skill_seeder(resources: Resources, embedder: Embedder | None = None) -> SkillSeeder:
    return SkillSeeder(
        resources.database.transaction,
        embedder or build_embedder(resources.settings),
        resources.clock,
        SqlSkillRepository,
    )


def build_skill_catalog(resources: Resources) -> DatabaseSkillCatalog:
    return DatabaseSkillCatalog(resources.database.transaction, SqlSkillRepository)


def build_skills_service(resources: Resources) -> SkillsService:
    embedder = build_embedder(resources.settings)
    return SkillsService(
        transaction=resources.database.transaction,
        store_factory=SqlSkillRepository,
        seeder=build_skill_seeder(resources, embedder),
        embedding_model=embedder.model,
    )


def build_user_skills_service(resources: Resources, enqueue_scan: EnqueueScan) -> UserSkillsService:
    return UserSkillsService(
        UserSkillDeps(
            transaction=resources.database.transaction,
            store_factory=SqlUserSkillRepository,
            assets=assets_for(resources),
            storage=resources.storage,
            clock=resources.clock,
            settings=PlatformSkillSettings(resources.redis_store),
            enqueue_scan=enqueue_scan,
            screen=SafetySkillScreen(resources),
            archives=SandboxedArchiveInspector(parse_process_for(resources.settings)),
        )
    )


def build_scan_runner(resources: Resources) -> SkillScanRunner:
    return SkillScanRunner(
        ScanDeps(
            transaction=resources.database.transaction,
            store_factory=SqlUserSkillRepository,
            scanner=scanner_for(resources),
            storage=resources.storage,
            clock=resources.clock,
            text_screen=SafetySkillScreen(resources),
        )
    )


def build_review_service(resources: Resources) -> SkillReviewService:
    return SkillReviewService(
        ReviewDeps(
            transaction=resources.database.transaction,
            store_factory=SqlUserSkillRepository,
            scanner=scanner_for(resources),
            clock=resources.clock,
        )
    )


def build_user_skill_catalog(resources: Resources) -> UserSkillCatalog:
    return UserSkillCatalog(resources.database.transaction, resources.storage, SqlUserSkillRepository)


def build_deleted_skill_purger(resources: Resources) -> DeletedSkillPurger:
    return DeletedSkillPurger(
        PurgeDeps(
            transaction=resources.database.transaction,
            store_factory=SqlUserSkillRepository,
            storage=resources.storage,
            clock=resources.clock,
        )
    )
