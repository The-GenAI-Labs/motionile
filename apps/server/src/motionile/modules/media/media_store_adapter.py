import hashlib
import re
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Final, cast
from uuid import UUID

import structlog
from pydantic import SecretStr, ValidationError
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import AppEnv, Settings
from motionile.core.http.safe_client import SafeHttpClient
from motionile.core.ids import new_id
from motionile.core.metrics import MediaSpendKind, emit_media_spend
from motionile.core.ratelimit.limiter import SCRIPT_PATH
from motionile.core.resources import Resources
from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm.config import LlmClientConfig, ProviderKeys
from motionile.engine.ai.llm.factory import build_llm_client
from motionile.engine.ai.llm.images import ImageBackend, ImageClientConfig, TracedImageGenerator, is_blocked_attempt
from motionile.engine.ai.llm.models import CallContext, LlmClient, LlmTask, LlmUsage, RoutingConfig, Tracer
from motionile.engine.ai.llm.routing import parse_routing
from motionile.engine.ai.llm.tracing import NoopTracer
from motionile.engine.ai.ports import PromptStore
from motionile.engine.ffmpeg import FfmpegTools
from motionile.engine.media import AssetProvenance, LikenessVerdict, MediaSource, SceneAssetRef
from motionile.engine.media.frames import FfmpegClipExtractor, FrameSequence
from motionile.engine.media.images.base import ImageGenerator, ImageRouter
from motionile.engine.media.images.bfl_flux3 import BflConfig, BflFlux3Backend
from motionile.engine.media.images.fake import FakeImageBackend
from motionile.engine.media.images.gemini_image import GeminiImageBackend, GeminiImageConfig
from motionile.engine.media.images.openai_gpt_image import OpenAiGptImageBackend, OpenAiImageConfig
from motionile.engine.media.likeness import AllowingLikenessModel, LikenessModel, LlmLikenessModel, rules_verdict
from motionile.engine.media.policy import MediaSwitches
from motionile.engine.media.ports import (
    ImageScreener,
    LikenessRequest,
    MediaItem,
    QueryWriter,
    StockRanker,
    StoredMedia,
)
from motionile.engine.media.queries import LlmQueryWriter
from motionile.engine.media.ranking import FakeStockRanker, LlmStockRanker
from motionile.engine.media.resolve import MediaDependencies, MediaResolver, ResolverConfig
from motionile.engine.media.screening import FakeImageScreener, LlmImageScreener
from motionile.engine.media.stock.base import StockProvider
from motionile.engine.media.stock.cache import CachedStockProvider
from motionile.engine.media.stock.catalog import StockCatalog
from motionile.engine.media.stock.fake import FakeStockProvider
from motionile.engine.media.stock.limits import LimitedStockProvider
from motionile.engine.media.stock.pexels import PexelsConfig, PexelsProvider
from motionile.engine.media.stock.pixabay import PixabayConfig, PixabayProvider
from motionile.engine.media.variants import Still, inspect_image
from motionile.engine.provenance.manifest import DigitalSourceType
from motionile.engine.provenance.xmp import ImageFormat, XmpError, write_digital_source_type
from motionile.engine.safety import SubjectType, TextSubject
from motionile.modules.credits import UsageEntry, UsageRecord, record_usage
from motionile.modules.media.assets import AssetService, AssetSpec
from motionile.modules.media.builders import assets_for
from motionile.modules.media.domain import AssetKind
from motionile.modules.media.keys import (
    scene_media_frames_key,
    scene_media_original_key,
    scene_media_variant_key,
)
from motionile.modules.media.models import Asset
from motionile.modules.media.scene_media_repository import (
    BLOCKED_IMAGE_USAGE_PREFIX,
    IMAGE_USAGE_PREFIX,
    SEARCH_USAGE_PREFIX,
    SceneMediaRepository,
    SqlSceneMediaRepository,
)
from motionile.modules.platform import PlatformService
from motionile.modules.prompts import build_prompt_store
from motionile.modules.safety import SafetyService, safety_service_for

logger = structlog.get_logger(__name__)

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type RepositoryFactory = Callable[[AsyncSession], SceneMediaRepository]

MEDIA_STAGE: Final = "media"
LLM_KEY_PREFIX: Final = "media-llm:"
WEBP: Final = "image/webp"
SEQUENCE_CONTENT_TYPE: Final = "image/webp"
EXTENSIONS: Final[Mapping[str, str]] = {
    "image/webp": "webp",
    "image/png": "png",
    "image/jpeg": "jpg",
    "video/mp4": "mp4",
}
AI_SYSTEM_INVALID: Final = re.compile(r"[^A-Za-z0-9 ._-]+")
AI_SYSTEM_LIMIT: Final = 64
UPLOAD_ROLE: Final = "photo"
UPLOAD_ALT_TEXT: Final = "Uploaded image"

BFL_CLIENT: Final = "media_bfl"
GEMINI_CLIENT: Final = "media_gemini"
PIXABAY_CLIENT: Final = "media_pixabay"
PEXELS_CLIENT: Final = "media_pexels"
BFL_HOSTS: Final = ("*.bfl.ai",)
GEMINI_HOSTS: Final = ("generativelanguage.googleapis.com",)
PIXABAY_HOSTS: Final = ("pixabay.com", "*.pixabay.com")
PEXELS_HOSTS: Final = ("api.pexels.com", "*.pexels.com")
IMAGE_READ_TIMEOUT_SECONDS: Final = 150.0
STOCK_READ_TIMEOUT_SECONDS: Final = 60.0
IMAGE_MAX_RESPONSE_BYTES: Final = 64 * 1024 * 1024
STOCK_MAX_RESPONSE_BYTES: Final = 128 * 1024 * 1024

SWITCH_KEYS: Final = ("media.enabled", "media.generation_enabled", "media.stock_enabled", "media.uploads_enabled")
QUOTA_NAMESPACE: Final = "media"
CACHE_NAMESPACE: Final = "media"

RESOLVER_KEY: Final = "media.resolver_parts"
LLM_KEY: Final = "media.llm"
PROMPTS_KEY: Final = "media.prompts"


@dataclass(frozen=True, slots=True)
class ClientSpec:
    name: str
    hosts: tuple[str, ...]
    read_timeout_seconds: float
    max_response_bytes: int


def media_http_client(resources: Resources, spec: ClientSpec) -> SafeHttpClient:
    existing = resources.provider_clients.get(spec.name)
    if existing is not None:
        return existing
    base = resources.settings.outbound_http
    outbound = base.model_copy(
        update={
            "read_timeout_seconds": max(base.read_timeout_seconds, spec.read_timeout_seconds),
            "max_response_bytes": max(base.max_response_bytes, spec.max_response_bytes),
        }
    )
    return resources.provider_clients.setdefault(spec.name, SafeHttpClient(outbound, allowed_hosts=spec.hosts))


BFL_SPEC: Final = ClientSpec(BFL_CLIENT, BFL_HOSTS, IMAGE_READ_TIMEOUT_SECONDS, IMAGE_MAX_RESPONSE_BYTES)
GEMINI_SPEC: Final = ClientSpec(GEMINI_CLIENT, GEMINI_HOSTS, IMAGE_READ_TIMEOUT_SECONDS, IMAGE_MAX_RESPONSE_BYTES)
PIXABAY_SPEC: Final = ClientSpec(PIXABAY_CLIENT, PIXABAY_HOSTS, STOCK_READ_TIMEOUT_SECONDS, STOCK_MAX_RESPONSE_BYTES)
PEXELS_SPEC: Final = ClientSpec(PEXELS_CLIENT, PEXELS_HOSTS, STOCK_READ_TIMEOUT_SECONDS, STOCK_MAX_RESPONSE_BYTES)


def usage_key(prefix: str, call_key: str) -> str:
    return prefix + hashlib.sha256(call_key.encode("utf-8")).hexdigest()


class RecordedMediaUsage:
    def __init__(self, transaction: Transaction, kind: MediaSpendKind) -> None:
        self._transaction = transaction
        self._kind: MediaSpendKind = kind

    def _prefix(self, context: CallContext) -> str:
        if self._kind == "stock_search":
            return SEARCH_USAGE_PREFIX
        return BLOCKED_IMAGE_USAGE_PREFIX if is_blocked_attempt(context) else IMAGE_USAGE_PREFIX

    async def record(self, context: CallContext, usage: LlmUsage) -> None:
        prefix = self._prefix(context)
        entry = UsageEntry(
            user_id=context.user_id,
            stage=context.stage,
            provider=usage.provider,
            key=usage_key(prefix, context.call_key),
            model=usage.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_micros_usd=usage.cost_micros_usd,
            job_id=context.job_id,
        )
        async with self._transaction() as session:
            await record_usage(session, entry)
        if prefix != BLOCKED_IMAGE_USAGE_PREFIX:
            emit_media_spend(self._kind, provider=usage.provider, cost_micros=usage.cost_micros_usd)


type TokenCounter = Callable[[AsyncSession, UUID], Awaitable[int]]


async def job_tokens_used(session: AsyncSession, job_id: UUID) -> int:
    statement = select(func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0)).where(
        UsageRecord.job_id == job_id
    )
    return int(await session.scalar(statement) or 0)


class MediaLlmLedger:
    def __init__(self, transaction: Transaction, used: TokenCounter = job_tokens_used) -> None:
        self._transaction = transaction
        self._used = used

    async def record(self, context: CallContext, task: LlmTask, usage: LlmUsage) -> None:
        del task
        entry = UsageEntry(
            user_id=context.user_id,
            stage=context.stage,
            provider=usage.provider,
            key=usage_key(LLM_KEY_PREFIX, context.call_key),
            model=usage.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_micros_usd=usage.cost_micros_usd,
            job_id=context.job_id,
        )
        async with self._transaction() as session:
            await record_usage(session, entry)

    async def tokens_used(self, job_id: UUID) -> int:
        async with self._transaction() as session:
            return await self._used(session, job_id)


class RedisStockCache:
    def __init__(self, resources: Resources) -> None:
        self._store = resources.redis_store

    def _key(self, key: str) -> str:
        return self._store.keys.key(CACHE_NAMESPACE, key)

    async def get(self, key: str) -> bytes | None:
        try:
            return await self._store.get(self._key(key))
        except (RedisError, OSError):
            logger.warning("media.stock_cache_unavailable", operation="get")
            return None

    async def set(self, key: str, value: bytes, ttl_seconds: int) -> None:
        try:
            await self._store.set(self._key(key), value, ttl=timedelta(seconds=ttl_seconds))
        except (RedisError, OSError):
            logger.warning("media.stock_cache_unavailable", operation="set")


class RedisQuotaStore:
    def __init__(self, resources: Resources) -> None:
        self._redis = resources.redis
        self._keys = resources.redis_store.keys
        self._script = resources.redis.register_script(SCRIPT_PATH.read_text(encoding="utf-8"))

    def _key(self, key: str) -> str:
        return self._keys.key(QUOTA_NAMESPACE, key)

    async def take(self, key: str, limit: int, window_seconds: int) -> bool:
        try:
            raw = cast(
                "list[int]",
                await self._script(keys=[self._key(key)], args=[new_id().hex, limit, window_seconds * 1000]),
            )
        except (RedisError, OSError):
            logger.warning("media.stock_quota_unavailable", operation="take")
            return True
        return bool(raw[0])

    async def block(self, key: str, seconds: float) -> None:
        milliseconds = max(int(seconds * 1000), 1)
        try:
            await self._redis.set(self._key(key), b"1", px=milliseconds)
        except (RedisError, OSError):
            logger.warning("media.stock_quota_unavailable", operation="block")

    async def blocked_for(self, key: str) -> float:
        try:
            remaining = int(await self._redis.pttl(self._key(key)))
        except (RedisError, OSError):
            logger.warning("media.stock_quota_unavailable", operation="blocked_for")
            return 0.0
        return remaining / 1000 if remaining > 0 else 0.0


@dataclass
class JobImageAllowance:
    remaining: int
    taken: int = 0

    async def take(self, user_id: UUID, job_id: UUID | None) -> bool:
        del user_id, job_id
        if self.remaining <= 0:
            return False
        self.remaining -= 1
        self.taken += 1
        return True


def ai_system_label(provenance: AssetProvenance) -> str:
    label = " ".join(part for part in (provenance.provider, provenance.model) if part)
    cleaned = AI_SYSTEM_INVALID.sub("-", label).strip(" .-_")[:AI_SYSTEM_LIMIT].strip()
    return cleaned if cleaned and cleaned[0].isalnum() else "Motionile"


def labelled_still(still: Still, provenance: AssetProvenance) -> bytes:
    if provenance.source is not MediaSource.GENERATED:
        return still.data
    try:
        return write_digital_source_type(
            still.data, ImageFormat.WEBP, DigitalSourceType.TRAINED_ALGORITHMIC_MEDIA, ai_system_label(provenance)
        )
    except XmpError:
        logger.warning("media.xmp_failed", provider=provenance.provider)
        raise


def provenance_json(provenance: AssetProvenance) -> dict[str, Any]:
    return provenance.model_dump(mode="json", by_alias=True, exclude_none=True)


def provenance_from(asset: Asset) -> AssetProvenance | None:
    if asset.provenance is None:
        return None
    try:
        return AssetProvenance.model_validate(asset.provenance)
    except ValidationError:
        logger.warning("media.provenance_unreadable", asset_id=str(asset.id))
        return None


class SceneMediaStore:
    def __init__(
        self,
        transaction: Transaction,
        assets: AssetService,
        repository: RepositoryFactory = SqlSceneMediaRepository,
    ) -> None:
        self._transaction = transaction
        self._assets = assets
        self._repository = repository

    async def save(self, item: MediaItem) -> SceneAssetRef:
        async with self._transaction() as session:
            repository = self._repository(session)
            provenance = item.provenance
            if item.original is not None:
                original_id = await self._store_original(session, repository, item)
                provenance = provenance.model_copy(update={"original_asset_id": original_id})
            if item.sequences:
                aspect, sequence = next(iter(item.sequences.items()))
                return await self._store_sequence(session, repository, item, provenance, (aspect, sequence))
            return await self._store_stills(session, repository, item, provenance)

    async def existing(self, user_id: UUID, asset_id: UUID) -> StoredMedia | None:
        async with self._transaction() as session:
            asset = (await self._repository(session).assets(user_id, [asset_id])).get(asset_id)
        if asset is None or asset.kind != AssetKind.SCENE_IMAGE.value:
            return None
        provenance = provenance_from(asset)
        variants = upload_variants(asset.metadata_)
        if provenance is None or provenance.source is not MediaSource.USER_UPLOAD or not variants:
            return None
        reference = SceneAssetRef(
            asset_id=asset.id,
            kind="image",
            role=UPLOAD_ROLE,
            alt_text=str(asset.metadata_.get("altText") or UPLOAD_ALT_TEXT),
            variants=variants,
        )
        return StoredMedia(asset=reference, provenance=provenance)

    async def _store_original(self, session: AsyncSession, repository: SceneMediaRepository, item: MediaItem) -> UUID:
        original = item.original
        if original is None:
            raise ValueError("the item has no original")
        extension = EXTENSIONS.get(original.media_type, "bin")
        stored = await self._assets.store_bytes(
            session,
            original.data,
            AssetSpec(
                key=scene_media_original_key(item.user_id, new_id(), extension),
                kind=AssetKind.MEDIA_ORIGINAL,
                content_type=original.media_type,
                owner_user_id=item.user_id,
                metadata={"requestId": item.request_id, "sceneId": item.scene_id},
            ),
        )
        await repository.set_provenance(item.user_id, stored.id, item.provenance.source.value, None)
        return stored.id

    async def _store_stills(
        self,
        session: AsyncSession,
        repository: SceneMediaRepository,
        item: MediaItem,
        provenance: AssetProvenance,
    ) -> SceneAssetRef:
        folder = new_id()
        variants: dict[AspectName, UUID] = {}
        for aspect, still in item.stills.items():
            stored = await self._assets.store_bytes(
                session,
                labelled_still(still, provenance),
                AssetSpec(
                    key=scene_media_variant_key(item.user_id, folder, aspect),
                    kind=AssetKind.SCENE_IMAGE,
                    content_type=still.media_type,
                    owner_user_id=item.user_id,
                    width=still.width,
                    height=still.height,
                    metadata={"aspect": aspect, "altText": item.alt_text, "role": item.role},
                ),
            )
            variants[aspect] = stored.id
        primary = next(iter(variants.values()))
        for aspect, asset_id in variants.items():
            await repository.set_provenance(
                item.user_id, asset_id, provenance.source.value, provenance_json(provenance)
            )
            if asset_id == primary and provenance.source is MediaSource.USER_UPLOAD:
                await repository.set_metadata(
                    item.user_id,
                    asset_id,
                    {
                        "aspect": aspect,
                        "altText": item.alt_text,
                        "role": item.role,
                        "variants": {name: str(value) for name, value in variants.items()},
                    },
                )
        return SceneAssetRef(asset_id=primary, kind="image", role=item.role, alt_text=item.alt_text, variants=variants)

    async def _store_sequence(
        self,
        session: AsyncSession,
        repository: SceneMediaRepository,
        item: MediaItem,
        provenance: AssetProvenance,
        chosen: tuple[AspectName, FrameSequence],
    ) -> SceneAssetRef:
        aspect, sequence = chosen
        folder = new_id()
        poster_id: UUID | None = None
        poster = item.stills.get(aspect)
        if poster is not None:
            stored_poster = await self._assets.store_bytes(
                session,
                poster.data,
                AssetSpec(
                    key=scene_media_variant_key(item.user_id, folder, aspect),
                    kind=AssetKind.SCENE_IMAGE,
                    content_type=poster.media_type,
                    owner_user_id=item.user_id,
                    width=poster.width,
                    height=poster.height,
                    metadata={"aspect": aspect, "poster": True},
                ),
            )
            poster_id = stored_poster.id
            await repository.set_provenance(
                item.user_id, poster_id, provenance.source.value, provenance_json(provenance)
            )
        stored = await self._assets.store_bytes(
            session,
            sequence.concatenated(),
            AssetSpec(
                key=scene_media_frames_key(item.user_id, folder),
                kind=AssetKind.SCENE_SEQUENCE,
                content_type=SEQUENCE_CONTENT_TYPE,
                owner_user_id=item.user_id,
                width=sequence.width,
                height=sequence.height,
                duration_ms=sequence.duration_ms,
                metadata={
                    "aspect": aspect,
                    "fps": sequence.fps,
                    "frameCount": sequence.frame_count,
                    "posterAssetId": str(poster_id) if poster_id is not None else None,
                },
            ),
        )
        await repository.set_provenance(item.user_id, stored.id, provenance.source.value, provenance_json(provenance))
        return SceneAssetRef(
            asset_id=stored.id,
            kind="sequence",
            role=item.role,
            alt_text=item.alt_text,
            fps=sequence.fps,
            frame_count=sequence.frame_count,
            duration_ms=sequence.duration_ms,
        )


def upload_variants(metadata: Mapping[str, Any]) -> dict[AspectName, UUID]:
    raw = metadata.get("variants")
    if not isinstance(raw, dict):
        return {}
    variants: dict[AspectName, UUID] = {}
    for name, value in cast("dict[str, object]", raw).items():
        if name in ("16:9", "9:16", "1:1") and isinstance(value, str):
            try:
                variants[name] = UUID(value)
            except ValueError:
                continue
    return variants


def likeness_subject_type(request: LikenessRequest) -> SubjectType:
    return SubjectType.STOCK_QUERY if request.subject == "stock_query" else SubjectType.GENERATION_PROMPT


class SafetyLikenessCheck:
    def __init__(self, model: LikenessModel, safety: SafetyService) -> None:
        self._model = model
        self._safety = safety

    async def check(self, request: LikenessRequest, context: CallContext) -> LikenessVerdict:
        refused = rules_verdict(request.text)
        provider = "likeness_rules" if refused is not None else "likeness_model"
        verdict = refused if refused is not None else await self._model.judge(request, context)
        subject = TextSubject(
            subject_type=likeness_subject_type(request),
            text=request.text,
            user_id=context.user_id,
            job_id=context.job_id,
            untrusted=False,
        )
        await self._safety.record_likeness(subject, verdict, provider=provider)
        return verdict


def image_uploads_enabled(settings: Settings) -> bool:
    return settings.app.env is not AppEnv.PRODUCTION or settings.safety.child_safety_configured


async def media_switches_for(resources: Resources) -> MediaSwitches:
    async with resources.database.session() as session:
        service = PlatformService(session, resources.redis_store)
        values = [await service.setting_value(key) for key in SWITCH_KEYS]
    enabled, generation, stock, uploads = (value is True for value in values)
    return MediaSwitches(
        enabled=enabled,
        generation_enabled=enabled and generation,
        stock_enabled=enabled and stock,
        uploads_enabled=enabled and uploads and image_uploads_enabled(resources.settings),
    )


async def setting_int(resources: Resources, key: str) -> int:
    async with resources.database.session() as session:
        value = await PlatformService(session, resources.redis_store).setting_value(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"setting {key} is not an integer")
    return value


class StaticRoutingProvider:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def routing(self) -> RoutingConfig:
        async with self._resources.database.session() as session:
            value = await PlatformService(session, self._resources.redis_store).setting_value("ai.model_routing")
        if not isinstance(value, str):
            raise TypeError("setting ai.model_routing is not a string")
        return parse_routing(value)


class SettingsTokenBudget:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def job_token_budget(self) -> int:
        return await setting_int(self._resources, "ai.job_token_budget")


def media_llm_for(resources: Resources) -> LlmClient:
    def build() -> LlmClient:
        settings = resources.settings
        return build_llm_client(
            use_fake=False,
            routing=StaticRoutingProvider(resources),
            ledger=MediaLlmLedger(resources.database.transaction),
            budget=SettingsTokenBudget(resources),
            tracer=NoopTracer(),
            config=LlmClientConfig(
                keys=ProviderKeys(anthropic=settings.ai.anthropic_api_key, openai=settings.openai.api_key)
            ),
        )

    return resources.shared_instance(LLM_KEY, build)


def media_prompts_for(resources: Resources) -> PromptStore:
    return resources.shared_instance(PROMPTS_KEY, lambda: build_prompt_store(resources))


def secret(value: SecretStr | None) -> SecretStr | None:
    return value if value is not None and value.get_secret_value() else None


def image_generators(resources: Resources, *, tracer: Tracer | None = None) -> ImageRouter:
    settings = resources.settings
    ledger = RecordedMediaUsage(resources.database.transaction, "generated_image")
    config = ImageClientConfig(cost_fallback_micros_usd=settings.images.cost_fallback_micros_usd)

    def traced(backend: ImageBackend) -> TracedImageGenerator:
        return TracedImageGenerator(backend, ledger=ledger, inspect=inspect_image, config=config, tracer=tracer)

    if settings.is_fake_providers:
        return ImageRouter([traced(FakeImageBackend())])
    generators: list[ImageGenerator] = []
    openai_key = secret(settings.openai.api_key)
    if openai_key is not None:
        generators.append(
            traced(OpenAiGptImageBackend(OpenAiImageConfig(api_key=openai_key, model=settings.images.openai_model)))
        )
    photographic: str | None = None
    second = settings.images.second_provider
    bfl_key = secret(settings.images.bfl_api_key)
    gemini_key = secret(settings.images.gemini_api_key)
    if second == "bfl" and bfl_key is not None:
        generators.append(traced(BflFlux3Backend(media_http_client(resources, BFL_SPEC), BflConfig(api_key=bfl_key))))
        photographic = "bfl"
    elif second == "gemini" and gemini_key is not None:
        generators.append(
            traced(GeminiImageBackend(media_http_client(resources, GEMINI_SPEC), GeminiImageConfig(api_key=gemini_key)))
        )
    return ImageRouter(generators, photographic=photographic)


def stock_providers(resources: Resources) -> list[StockProvider]:
    settings = resources.settings
    if settings.is_fake_providers:
        return [FakeStockProvider("pixabay"), FakeStockProvider("pexels")]
    cache = RedisStockCache(resources)
    quotas = RedisQuotaStore(resources)
    providers: list[StockProvider] = []
    pixabay_key = secret(settings.stock.pixabay_api_key)
    if pixabay_key is not None:
        pixabay = PixabayProvider(media_http_client(resources, PIXABAY_SPEC), PixabayConfig(api_key=pixabay_key))
        providers.append(CachedStockProvider(LimitedStockProvider(pixabay, quotas), cache))
    pexels_key = secret(settings.stock.pexels_api_key)
    if pexels_key is not None:
        pexels = PexelsProvider(media_http_client(resources, PEXELS_SPEC), PexelsConfig(api_key=pexels_key))
        providers.append(CachedStockProvider(LimitedStockProvider(pexels, quotas, quota=lambda: pexels.quota), cache))
    return providers


def stock_catalog_for(resources: Resources) -> StockCatalog:
    def build() -> StockCatalog:
        usage = RecordedMediaUsage(resources.database.transaction, "stock_search")
        return StockCatalog(stock_providers(resources), usage=usage)

    return resources.shared_instance("media.stock_catalog", build)


@dataclass(frozen=True, slots=True)
class ResolverParts:
    images: ImageRouter
    stock: StockCatalog
    store: SceneMediaStore
    screener: ImageScreener
    likeness_model: LikenessModel
    queries: QueryWriter | None
    clips: FfmpegClipExtractor
    ranker: StockRanker


def resolver_parts(resources: Resources) -> ResolverParts:
    def build() -> ResolverParts:
        settings = resources.settings
        render = settings.render
        clips = FfmpegClipExtractor(
            FfmpegTools(ffmpeg=render.ffmpeg_path, ffprobe=render.ffprobe_path),
            scratch=Path(render.work_directory) if render.work_directory is not None else None,
        )
        store = SceneMediaStore(resources.database.transaction, assets_for(resources))
        if settings.is_fake_providers:
            return ResolverParts(
                images=image_generators(resources),
                stock=stock_catalog_for(resources),
                store=store,
                screener=FakeImageScreener(),
                likeness_model=AllowingLikenessModel(),
                queries=None,
                clips=clips,
                ranker=FakeStockRanker(),
            )
        llm = media_llm_for(resources)
        prompts = media_prompts_for(resources)
        return ResolverParts(
            images=image_generators(resources),
            stock=stock_catalog_for(resources),
            store=store,
            screener=LlmImageScreener(llm, prompts),
            likeness_model=LlmLikenessModel(llm, prompts),
            queries=LlmQueryWriter(llm, prompts),
            clips=clips,
            ranker=LlmStockRanker(llm, prompts),
        )

    return resources.shared_instance(RESOLVER_KEY, build)


def media_resolver_for(
    resources: Resources,
    *,
    allowance: JobImageAllowance,
    switches: MediaSwitches,
    max_clip_seconds: int = 8,
) -> MediaResolver:
    parts = resolver_parts(resources)
    safety = safety_service_for(None, resources)
    dependencies = MediaDependencies(
        safety=safety,
        likeness=SafetyLikenessCheck(parts.likeness_model, safety),
        screener=parts.screener,
        store=parts.store,
        allowance=allowance,
        images=parts.images,
        stock=parts.stock,
        clips=parts.clips,
        queries=parts.queries,
        ranker=parts.ranker,
    )
    config = ResolverConfig(switches=switches, stage=MEDIA_STAGE, max_clip_ms=max_clip_seconds * 1000)
    return MediaResolver(dependencies, config)


def scene_media_store_for(resources: Resources) -> SceneMediaStore:
    return resolver_parts(resources).store
