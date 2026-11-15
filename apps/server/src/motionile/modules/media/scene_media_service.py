import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Literal, cast
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm.models import CallContext
from motionile.engine.ai.storyboard_v3 import MediaRequest, MediaRole, MediaSelection, StockProviderName
from motionile.engine.media import AssetProvenance, MediaSource, SceneAssetRef
from motionile.engine.media.likeness import rules_verdict
from motionile.engine.media.policy import MediaSwitches
from motionile.engine.media.ports import MediaItem, OriginalMedia
from motionile.engine.media.resolve import MediaFallback, MediaJob, MediaResolver, ResolvedMedia
from motionile.engine.media.stock.base import (
    ATTRIBUTION_LINKS,
    StockError,
    StockHit,
    StockQuery,
    StockQueryInvalidError,
    attribution_text,
    license_accepted,
)
from motionile.engine.media.stock.catalog import StockCatalog
from motionile.engine.media.variants import UnsupportedImageError, build_variants_async, inspect_image
from motionile.engine.safety import ImageSubject, SubjectType, TextSubject
from motionile.modules.media.builders import delivery_for
from motionile.modules.media.delivery import MediaDelivery
from motionile.modules.media.media_store_adapter import (
    MEDIA_STAGE,
    JobImageAllowance,
    SceneMediaStore,
    media_resolver_for,
    media_switches_for,
    provenance_from,
    scene_media_store_for,
    setting_int,
    stock_catalog_for,
)
from motionile.modules.media.models import Asset
from motionile.modules.media.scene_media_exceptions import (
    JobMediaNotFoundError,
    MediaUnavailableError,
    RightsAttestationRequiredError,
    SceneUploadInvalidError,
    SceneUploadTooLargeError,
    StockItemNotFoundError,
    StockSearchUnavailableError,
)
from motionile.modules.media.scene_media_repository import (
    REMOVED,
    JobMediaRecord,
    ReadyMedia,
    SceneMediaRecord,
    SceneMediaRepository,
    SqlSceneMediaRepository,
)
from motionile.modules.media.scene_media_schemas import (
    MAX_MEDIA_CREDITS,
    AttributionLinkView,
    JobMediaView,
    MediaCreditView,
    MediaUsageRow,
    MediaUsageView,
    SceneMediaCredit,
    SceneMediaView,
    SceneUploadView,
    StockItemView,
    StockResolveRequest,
    StockResolveResponse,
    StockSearchQuery,
    StockSearchResult,
)
from motionile.modules.safety import ImageUploadsUnavailableError, SafetyService, raise_for_verdict, safety_service_for

logger = structlog.get_logger(__name__)

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type RepositoryFactory = Callable[[AsyncSession], SceneMediaRepository]
type SwitchSource = Callable[[], Awaitable[MediaSwitches]]
type ByteLimitSource = Callable[[], Awaitable[int]]
type OutcomeStatus = Literal["ready", "fallback", "removed"]

UPLOAD_ASPECTS: Final[tuple[AspectName, ...]] = ("16:9", "9:16", "1:1")
UPLOAD_ALT_TEXT: Final = "Uploaded image"
UPLOAD_REQUEST_ID: Final = "upload"
PROCESSING_TIMEOUT_SECONDS: Final = 30.0
UNKNOWN_MEDIA_TYPE: Final = "application/octet-stream"
MAX_CLIP_SECONDS_KEY: Final = "media.max_clip_seconds"
SCENE_UPLOAD_MAX_BYTES_KEY: Final = "media.scene_upload_max_bytes"
HTTPS_PREFIX: Final = "https://"
PNG_MAGIC: Final = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC: Final = b"\xff\xd8\xff"
RIFF_MAGIC: Final = b"RIFF"
WEBP_MAGIC: Final = b"WEBP"


def sniff_image_type(data: bytes) -> str | None:
    if data.startswith(PNG_MAGIC):
        return "image/png"
    if data.startswith(JPEG_MAGIC):
        return "image/jpeg"
    if data[:4] == RIFF_MAGIC and data[8:12] == WEBP_MAGIC:
        return "image/webp"
    return None


@dataclass(frozen=True, slots=True)
class SceneScope:
    user_id: UUID
    job_id: UUID
    scene_id: UUID
    scene_key: str


@dataclass(frozen=True, slots=True)
class SceneMediaOutcome:
    request_id: str
    status: OutcomeStatus
    asset: SceneAssetRef | None
    provenance: AssetProvenance | None
    failure_code: str | None
    generated_images: int
    cost_micros_usd: int
    attribution: str | None


@dataclass(frozen=True, slots=True)
class MediaDisclosureCounts:
    photographic_generated_images: int
    generated_clips: int


def ready_media(outcome: ResolvedMedia, poster_id: UUID | None) -> ReadyMedia:
    asset = outcome.asset
    variants = {aspect: str(asset_id) for aspect, asset_id in asset.variants.items()}
    if asset.kind == "sequence":
        return ReadyMedia(outcome.source.value, poster_id, asset.asset_id, variants)
    return ReadyMedia(outcome.source.value, asset.asset_id, None, variants)


def selection_satisfied(
    selection: MediaSelection, record: SceneMediaRecord, provenance: AssetProvenance | None
) -> bool:
    if selection.kind == "upload":
        return record.asset_id == selection.asset_id and record.source == MediaSource.USER_UPLOAD.value
    if selection.kind == "stock":
        return (
            provenance is not None
            and provenance.source is MediaSource.STOCK
            and provenance.provider == selection.provider
            and provenance.stock_id == selection.stock_id
        )
    return True


def asset_metadata_int(asset: Asset, name: str) -> int | None:
    value = asset.metadata_.get(name)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def poster_of(asset: Asset) -> UUID | None:
    value = asset.metadata_.get("posterAssetId")
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def reference_from(
    record: SceneMediaRecord, request: MediaRequest | None, assets: Mapping[UUID, Asset]
) -> SceneAssetRef | None:
    role = request.role if request is not None else record.role
    if record.sequence_asset_id is not None:
        sequence = assets.get(record.sequence_asset_id)
        if sequence is None:
            return None
        alt = request.alt_text if request is not None else str(sequence.metadata_.get("altText") or "Scene clip")
        return SceneAssetRef(
            asset_id=sequence.id,
            kind="sequence",
            role=cast("MediaRole", role),
            alt_text=alt,
            fps=asset_metadata_int(sequence, "fps"),
            frame_count=asset_metadata_int(sequence, "frameCount"),
            duration_ms=sequence.duration_ms,
        )
    if record.asset_id is None:
        return None
    primary = assets.get(record.asset_id)
    variants: dict[AspectName, UUID] = {}
    for aspect, value in record.variants.items():
        if aspect in UPLOAD_ASPECTS:
            variants[aspect] = UUID(value)
    if primary is None or not variants:
        return None
    alt = request.alt_text if request is not None else str(primary.metadata_.get("altText") or "Scene image")
    return SceneAssetRef(
        asset_id=primary.id,
        kind="image",
        role=cast("MediaRole", role),
        alt_text=alt,
        variants=variants,
    )


def record_asset_ids(record: SceneMediaRecord) -> list[UUID]:
    return [asset_id for asset_id in (record.asset_id, record.sequence_asset_id) if asset_id is not None]


def credit_of(provenance: AssetProvenance) -> SceneMediaCredit:
    return SceneMediaCredit(
        source=cast("Literal['generated', 'stock', 'user_upload']", provenance.source.value),
        provider=provenance.provider,
        attribution=provenance.attribution_text,
        author_name=provenance.author_name,
        author_url=provenance.author_url,
        page_url=provenance.page_url,
        license_name=provenance.license_name,
        license_url=provenance.license_url,
    )


def https_only(value: str | None) -> str | None:
    return value if value is not None and value.startswith(HTTPS_PREFIX) else None


def media_credit_of(provenance: AssetProvenance) -> MediaCreditView | None:
    if provenance.provider is None:
        return None
    if provenance.source is MediaSource.GENERATED:
        return MediaCreditView(
            provider=provenance.provider,
            generated=True,
            author_name=None,
            author_url=None,
            page_url=None,
            license_name=None,
            license_url=None,
        )
    if provenance.source is not MediaSource.STOCK:
        return None
    return MediaCreditView(
        provider=provenance.provider,
        generated=False,
        author_name=provenance.author_name,
        author_url=https_only(provenance.author_url),
        page_url=https_only(provenance.page_url),
        license_name=provenance.license_name,
        license_url=https_only(provenance.license_url),
    )


def media_credits_from(records: Sequence[JobMediaRecord], assets: Mapping[UUID, Asset]) -> list[MediaCreditView]:
    found: list[MediaCreditView] = []
    for item in records:
        record = item.media
        main_id = record.sequence_asset_id or record.asset_id
        if not record.ready or main_id is None or main_id not in assets:
            continue
        provenance = provenance_from(assets[main_id])
        credit = media_credit_of(provenance) if provenance is not None else None
        if credit is not None:
            found.append(credit)
    return list(dict.fromkeys(found))[:MAX_MEDIA_CREDITS]


def attribution_links(providers: Sequence[StockProviderName]) -> list[AttributionLinkView]:
    return [
        AttributionLinkView(provider=link.provider, text=link.text, url=link.url)
        for name in dict.fromkeys(providers)
        for link in (ATTRIBUTION_LINKS[name],)
    ]


def stock_item_view(hit: StockHit) -> StockItemView:
    candidate = hit.candidate
    return StockItemView(
        provider=candidate.provider,
        stock_id=candidate.stock_id,
        kind=candidate.kind,
        preview_url=candidate.preview_url,
        page_url=candidate.page_url,
        author_name=candidate.author_name,
        author_url=candidate.author_url,
        width=candidate.width,
        height=candidate.height,
        duration_ms=candidate.duration_ms,
        license_name=candidate.license_name,
        license_url=candidate.license_url,
        attribution=attribution_text(candidate),
    )


class SceneMediaService:
    def __init__(
        self,
        transaction: Transaction,
        delivery: MediaDelivery,
        repository: RepositoryFactory = SqlSceneMediaRepository,
    ) -> None:
        self._transaction = transaction
        self._delivery = delivery
        self._repository = repository

    async def resolve_scene(
        self, scope: SceneScope, requests: Sequence[MediaRequest], job: MediaJob, resolver: MediaResolver
    ) -> list[SceneMediaOutcome]:
        outcomes: list[SceneMediaOutcome] = []
        for request in requests:
            outcomes.append(await self._resolve_one(scope, request, job, resolver))
        return outcomes

    async def _resolve_one(
        self, scope: SceneScope, request: MediaRequest, job: MediaJob, resolver: MediaResolver
    ) -> SceneMediaOutcome:
        async with self._transaction() as session:
            repository = self._repository(session)
            if not await repository.scene_owned(scope.user_id, scope.scene_id):
                raise JobMediaNotFoundError
            record = await repository.claim(scope.user_id, scope.scene_id, request.id, request.role)
            if request.selection.kind == "none":
                await repository.mark_removed(record.id, scope.user_id)
                return SceneMediaOutcome(request.id, "removed", None, None, None, 0, 0, None)
            existing = await self._existing(repository, scope.user_id, record, request)
            if existing is not None:
                return existing
            if record.status == "fallback" and record.exhausted:
                return SceneMediaOutcome(request.id, "fallback", None, None, record.failure_code, 0, 0, None)
        result = await resolver.resolve(request, job)
        async with self._transaction() as session:
            repository = self._repository(session)
            if isinstance(result, MediaFallback):
                await repository.mark_fallback(record.id, scope.user_id, result.code.value)
                return SceneMediaOutcome(
                    request.id,
                    "fallback",
                    None,
                    None,
                    result.code.value,
                    result.generated_images,
                    result.cost_micros_usd,
                    None,
                )
            poster_id = None
            if result.asset.kind == "sequence":
                sequence = (await repository.assets(scope.user_id, [result.asset.asset_id])).get(result.asset.asset_id)
                poster_id = poster_of(sequence) if sequence is not None else None
            await repository.mark_ready(record.id, scope.user_id, ready_media(result, poster_id))
        return SceneMediaOutcome(
            request.id,
            "ready",
            result.asset,
            result.provenance,
            None,
            result.generated_images,
            result.cost_micros_usd,
            result.attribution,
        )

    async def _existing(
        self, repository: SceneMediaRepository, user_id: UUID, record: SceneMediaRecord, request: MediaRequest
    ) -> SceneMediaOutcome | None:
        if not record.ready:
            return None
        assets = await repository.assets(user_id, record_asset_ids(record))
        main_id = record.sequence_asset_id or record.asset_id
        provenance = provenance_from(assets[main_id]) if main_id is not None and main_id in assets else None
        if not selection_satisfied(request.selection, record, provenance):
            return None
        reference = reference_from(record, request, assets)
        if reference is None:
            return None
        attribution = provenance.attribution_text if provenance is not None else None
        return SceneMediaOutcome(request.id, "ready", reference, provenance, None, 0, 0, attribution)

    async def reset(self, user_id: UUID, scene_id: UUID, request_key: str) -> bool:
        async with self._transaction() as session:
            return await self._repository(session).reset(user_id, scene_id, request_key)

    async def _job_records(self, user_id: UUID, job_id: UUID) -> tuple[list[JobMediaRecord], dict[UUID, Asset]]:
        async with self._transaction() as session:
            repository = self._repository(session)
            if not await repository.job_owned(user_id, job_id):
                raise JobMediaNotFoundError
            return await self._records_with_assets(repository, user_id, job_id)

    async def _records_with_assets(
        self, repository: SceneMediaRepository, user_id: UUID, job_id: UUID
    ) -> tuple[list[JobMediaRecord], dict[UUID, Asset]]:
        records = await repository.job_records(user_id, job_id)
        wanted = [asset_id for item in records for asset_id in record_asset_ids(item.media)]
        return records, await repository.assets(user_id, wanted)

    async def media_credits(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> list[MediaCreditView]:
        records, assets = await self._records_with_assets(self._repository(session), user_id, job_id)
        return media_credits_from(records, assets)

    async def ready_assets(self, user_id: UUID, job_id: UUID) -> list[SceneAssetRef]:
        records, assets = await self._job_records(user_id, job_id)
        references = [reference_from(item.media, None, assets) for item in records if item.media.ready]
        return [reference for reference in references if reference is not None]

    async def generated_images(self, user_id: UUID, job_id: UUID) -> int:
        async with self._transaction() as session:
            repository = self._repository(session)
            if not await repository.job_owned(user_id, job_id):
                raise JobMediaNotFoundError
            return await repository.generated_image_count(job_id)

    async def disclosure_counts(self, user_id: UUID, job_id: UUID) -> MediaDisclosureCounts:
        records, assets = await self._job_records(user_id, job_id)
        photographic = clips = 0
        for item in records:
            record = item.media
            main_id = record.sequence_asset_id or record.asset_id
            if not record.ready or main_id is None or main_id not in assets:
                continue
            provenance = provenance_from(assets[main_id])
            if provenance is None or provenance.source is not MediaSource.GENERATED:
                continue
            if record.sequence_asset_id is not None:
                clips += 1
            elif provenance.photographic:
                photographic += 1
        return MediaDisclosureCounts(photographic_generated_images=photographic, generated_clips=clips)

    async def job_media(self, user_id: UUID, job_id: UUID) -> JobMediaView:
        records, assets = await self._job_records(user_id, job_id)
        items: list[SceneMediaView] = []
        stock_credits: list[str] = []
        providers: list[StockProviderName] = []
        for item in records:
            view, provenance = await self._view(item, assets)
            items.append(view)
            if provenance is not None and provenance.source is MediaSource.STOCK and provenance.attribution_text:
                stock_credits.append(provenance.attribution_text)
                if provenance.provider in ATTRIBUTION_LINKS:
                    providers.append(cast("StockProviderName", provenance.provider))
        return JobMediaView(
            items=items, credits=list(dict.fromkeys(stock_credits)), attribution_links=attribution_links(providers)
        )

    async def _view(
        self, item: JobMediaRecord, assets: Mapping[UUID, Asset]
    ) -> tuple[SceneMediaView, AssetProvenance | None]:
        record = item.media
        main_id = record.sequence_asset_id or record.asset_id
        provenance = provenance_from(assets[main_id]) if main_id is not None and main_id in assets else None
        preview = assets.get(record.asset_id) if record.asset_id is not None else None
        preview_url = (
            await self._delivery.url_for(preview.storage_key, owner_user_id=record.user_id)
            if preview is not None
            else None
        )
        kind: Literal["image", "sequence"] | None = None
        if record.ready:
            kind = "sequence" if record.sequence_asset_id is not None else "image"
        view = SceneMediaView(
            id=record.id,
            scene_id=item.scene_key,
            position=item.position,
            request_id=record.request_key,
            role=cast("MediaRole", record.role),
            status=cast("Literal['pending', 'ready', 'fallback', 'removed']", record.status),
            source=cast("Literal['generated', 'stock', 'user_upload'] | None", record.source),
            kind=kind,
            asset_id=main_id if record.ready else None,
            preview_url=preview_url,
            failure_code=record.failure_code,
            ai_generated=provenance is not None and provenance.source is MediaSource.GENERATED,
            credit=credit_of(provenance) if provenance is not None and record.status != REMOVED else None,
        )
        return view, provenance


class StockSearchService:
    def __init__(self, catalog: StockCatalog, safety: SafetyService, switches: SwitchSource) -> None:
        self._catalog = catalog
        self._safety = safety
        self._switches = switches

    async def _require_stock(self) -> None:
        switches = await self._switches()
        if not switches.stock_enabled:
            raise MediaUnavailableError
        if not self._catalog.configured:
            raise StockSearchUnavailableError

    async def _check_query(self, user_id: UUID, text: str) -> None:
        subject = TextSubject(subject_type=SubjectType.STOCK_QUERY, text=text, user_id=user_id)
        raise_for_verdict(await self._safety.check_text(subject))
        refused = rules_verdict(text)
        if refused is not None:
            raise_for_verdict(await self._safety.record_likeness(subject, refused, provider="likeness_rules"))

    async def search(self, user_id: UUID, query: StockSearchQuery) -> StockSearchResult:
        await self._require_stock()
        await self._check_query(user_id, query.q)
        try:
            stock_query = StockQuery(text=query.q, kind=query.kind, orientation=query.orientation, page=query.page)
        except StockQueryInvalidError:
            return StockSearchResult(items=[], attribution_links=attribution_links(self._catalog.names))
        context = CallContext(user_id=user_id, job_id=None, stage=MEDIA_STAGE, call_key=f"stock-search:{new_id()}")
        result = await self._catalog.search(stock_query, context)
        if result.failed and not result.searched:
            raise StockSearchUnavailableError
        return StockSearchResult(
            items=[stock_item_view(hit) for hit in result.hits],
            attribution_links=attribution_links(self._catalog.names),
        )

    async def resolve(self, user_id: UUID, request: StockResolveRequest) -> StockResolveResponse:
        del user_id
        await self._require_stock()
        provider = self._catalog.provider(request.provider)
        if provider is None:
            raise StockItemNotFoundError
        try:
            hit = await provider.lookup(request.kind, request.stock_id)
        except StockError:
            raise StockSearchUnavailableError from None
        if hit is None or not license_accepted(hit.candidate):
            raise StockItemNotFoundError
        return StockResolveResponse(item=stock_item_view(hit), attribution_links=attribution_links([request.provider]))


@dataclass(frozen=True, slots=True)
class SceneUploadService:
    store: SceneMediaStore
    safety: SafetyService
    delivery: MediaDelivery
    switches: SwitchSource
    transaction: Transaction
    max_bytes: ByteLimitSource
    repository: RepositoryFactory = SqlSceneMediaRepository

    async def _require_uploads(self) -> None:
        switches = await self.switches()
        if not switches.enabled:
            raise MediaUnavailableError
        if not switches.uploads_enabled:
            raise ImageUploadsUnavailableError

    async def upload_limit(self) -> int:
        await self._require_uploads()
        return await self.max_bytes()

    async def upload(self, user_id: UUID, data: bytes, *, rights_attested: bool) -> SceneUploadView:
        await self._require_uploads()
        if len(data) > await self.max_bytes():
            raise SceneUploadTooLargeError
        if not rights_attested:
            raise RightsAttestationRequiredError
        sniffed = sniff_image_type(data)
        subject = ImageSubject(subject_type=SubjectType.SCENE_IMAGE, user_id=user_id)
        verdict = await self.safety.screen_upload(
            subject, data, sniffed or UNKNOWN_MEDIA_TYPE, is_image=sniffed is not None
        )
        raise_for_verdict(verdict)
        if sniffed is None:
            raise SceneUploadInvalidError
        try:
            facts = inspect_image(data)
        except UnsupportedImageError:
            raise SceneUploadInvalidError from None
        if facts.media_type != sniffed:
            raise SceneUploadInvalidError
        try:
            stills = await asyncio.wait_for(
                build_variants_async(data, UPLOAD_ASPECTS), timeout=PROCESSING_TIMEOUT_SECONDS
            )
        except (UnsupportedImageError, TimeoutError):
            raise SceneUploadInvalidError from None
        provenance = AssetProvenance(source=MediaSource.USER_UPLOAD, rights_attested_at=datetime.now(UTC))
        reference = await self.store.save(
            MediaItem(
                user_id=user_id,
                job_id=None,
                scene_id=UPLOAD_REQUEST_ID,
                request_id=UPLOAD_REQUEST_ID,
                role="photo",
                alt_text=UPLOAD_ALT_TEXT,
                provenance=provenance,
                original=OriginalMedia(data=data, media_type=facts.media_type),
                stills=stills,
            )
        )
        primary = stills[UPLOAD_ASPECTS[0]]
        preview_key = await self._preview_key(user_id, reference.asset_id)
        return SceneUploadView(
            asset_id=reference.asset_id,
            kind="image",
            width=primary.width,
            height=primary.height,
            variants=dict(reference.variants),
            preview_url=await self.delivery.url_for(preview_key, owner_user_id=user_id),
        )

    async def _preview_key(self, user_id: UUID, asset_id: UUID) -> str:
        async with self.transaction() as session:
            asset = (await self.repository(session).assets(user_id, [asset_id])).get(asset_id)
        if asset is None:
            raise SceneUploadInvalidError
        return asset.storage_key


class MediaUsageService:
    def __init__(self, transaction: Transaction, repository: RepositoryFactory = SqlSceneMediaRepository) -> None:
        self._transaction = transaction
        self._repository = repository

    async def usage(self, days: int, *, now: datetime | None = None) -> MediaUsageView:
        since = (now or datetime.now(UTC)) - timedelta(days=days)
        async with self._transaction() as session:
            rows = await self._repository(session).usage_since(since)
        views = [
            MediaUsageRow(
                provider=row.provider,
                kind=cast("Literal['generated_image', 'stock_search']", row.kind),
                count=row.count,
                cost_micros_usd=row.cost_micros_usd,
            )
            for row in rows
        ]
        return MediaUsageView(
            since=since,
            rows=views,
            generated_images=sum(row.count for row in views if row.kind == "generated_image"),
            stock_searches=sum(row.count for row in views if row.kind == "stock_search"),
            cost_micros_usd=sum(row.cost_micros_usd for row in views),
        )


def switch_source_for(resources: Resources) -> SwitchSource:
    async def read() -> MediaSwitches:
        return await media_switches_for(resources)

    return read


async def job_resolver_for(resources: Resources, *, remaining_images: int) -> MediaResolver:
    switches = await media_switches_for(resources)
    clip_seconds = await setting_int(resources, MAX_CLIP_SECONDS_KEY)
    return media_resolver_for(
        resources,
        allowance=JobImageAllowance(remaining=max(remaining_images, 0)),
        switches=switches,
        max_clip_seconds=clip_seconds,
    )


def scene_media_service_for(resources: Resources) -> SceneMediaService:
    return resources.shared_instance(
        "media.scene_media_service",
        lambda: SceneMediaService(resources.database.transaction, delivery_for(resources)),
    )


def stock_search_service_for(resources: Resources) -> StockSearchService:
    return StockSearchService(
        stock_catalog_for(resources), safety_service_for(None, resources), switch_source_for(resources)
    )


def scene_upload_limit_for(resources: Resources) -> ByteLimitSource:
    async def read() -> int:
        return await setting_int(resources, SCENE_UPLOAD_MAX_BYTES_KEY)

    return read


def scene_upload_service_for(resources: Resources) -> SceneUploadService:
    return SceneUploadService(
        scene_media_store_for(resources),
        safety_service_for(None, resources),
        delivery_for(resources),
        switch_source_for(resources),
        resources.database.transaction,
        scene_upload_limit_for(resources),
    )


def media_usage_service_for(resources: Resources) -> MediaUsageService:
    return MediaUsageService(resources.database.transaction)
