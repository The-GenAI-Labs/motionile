from datetime import timedelta
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import AppEnv, RenderSettings, Settings
from motionile.core.resources import Resources
from motionile.engine.audio.providers.elevenlabs import (
    ElevenLabsApi,
    ElevenLabsConfig,
    ElevenLabsPronunciationDictionaries,
)
from motionile.modules.brand.preview import (
    BrandPreviewRenderer,
    BrandPreviewService,
    BrandResolver,
    EnqueuePreview,
    PreviewDeps,
    RendererDeps,
)
from motionile.modules.brand.preview_state import RedisPreviewStates
from motionile.modules.brand.pronunciation_sync import DictionaryTarget, PronunciationSyncer
from motionile.modules.brand.repository import SqlBrandFontRepository, SqlBrandProfileRepository
from motionile.modules.brand.runtime import PlatformBrandRuntime
from motionile.modules.brand.safety import BrandSafety
from motionile.modules.brand.service import BrandService, BrandServiceDeps, EnqueueArchive, EnqueueSync
from motionile.modules.media import assets_for, still_capture_for
from motionile.modules.safety import safety_service_for

DICTIONARIES_KEY: Final = "brand.elevenlabs_dictionaries"
ELEVENLABS: Final = "elevenlabs"


def image_uploads_enabled(settings: Settings) -> bool:
    return settings.app.env is not AppEnv.PRODUCTION or settings.safety.child_safety_configured


def dictionary_target(resources: Resources) -> DictionaryTarget | None:
    settings = resources.settings
    eleven = settings.elevenlabs
    if settings.is_fake_providers or settings.audio.tts_provider != ELEVENLABS or eleven.api_key is None:
        return None
    client = resources.provider_clients.get(ELEVENLABS)
    if client is None:
        return None
    config = ElevenLabsConfig(
        api_key=eleven.api_key,
        base_url=eleven.api_base_url,
        tts_model=eleven.tts_model,
        stt_model=eleven.stt_model,
        cost_micros_per_1k_chars=eleven.cost_micros_per_1k_chars,
    )
    dictionaries = resources.shared_instance(
        DICTIONARIES_KEY, lambda: ElevenLabsPronunciationDictionaries(ElevenLabsApi(client, config))
    )
    return DictionaryTarget(dictionaries, eleven.tts_model)


def preview_max_wait(render: RenderSettings) -> timedelta:
    return timedelta(seconds=render.preview_max_wait_seconds)


def preview_pending_ttl(render: RenderSettings) -> timedelta:
    return preview_max_wait(render) + timedelta(seconds=render.stage_timeout_seconds)


def safety_factory(resources: Resources) -> "SafetyBinding":
    return SafetyBinding(resources)


class SafetyBinding:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    def __call__(self, session: AsyncSession) -> BrandSafety:
        return safety_service_for(session, self._resources)


def build_brand_service(
    resources: Resources, enqueue_sync: EnqueueSync, enqueue_archive: EnqueueArchive
) -> BrandService:
    settings = resources.settings
    return BrandService(
        BrandServiceDeps(
            transaction=resources.database.transaction,
            profiles=SqlBrandProfileRepository,
            fonts=SqlBrandFontRepository,
            runtime=PlatformBrandRuntime(resources.redis_store),
            safety=safety_factory(resources),
            assets=assets_for(resources),
            storage=resources.storage,
            clock=resources.clock,
            enqueue_sync=enqueue_sync,
            enqueue_archive=enqueue_archive,
            logo_url_ttl=timedelta(seconds=settings.media.signed_url_ttl_seconds),
            image_uploads_enabled=image_uploads_enabled(settings),
            dictionary_target=dictionary_target(resources),
            preview_states=RedisPreviewStates(resources.redis_store),
        )
    )


def build_preview_service(resources: Resources, brand: BrandResolver, enqueue: EnqueuePreview) -> BrandPreviewService:
    return BrandPreviewService(
        PreviewDeps(
            brand=brand,
            states=RedisPreviewStates(resources.redis_store),
            storage=resources.storage,
            clock=resources.clock,
            url_ttl=timedelta(seconds=resources.settings.media.signed_url_ttl_seconds),
            enqueue=enqueue,
            pending_ttl=preview_pending_ttl(resources.settings.render),
        )
    )


def build_preview_renderer(resources: Resources, brand: BrandResolver) -> BrandPreviewRenderer:
    return BrandPreviewRenderer(
        RendererDeps(
            brand=brand,
            states=RedisPreviewStates(resources.redis_store),
            storage=resources.storage,
            clock=resources.clock,
            capture=still_capture_for(resources),
            max_wait=preview_max_wait(resources.settings.render),
        )
    )


def build_syncer(resources: Resources) -> PronunciationSyncer:
    return PronunciationSyncer(
        resources.database.transaction, SqlBrandProfileRepository, dictionary_target(resources), resources.clock
    )
