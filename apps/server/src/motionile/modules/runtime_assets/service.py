import asyncio
import hashlib
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Final, Protocol, cast
from uuid import UUID

import structlog
from PIL import Image
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.core.storage.base import Storage
from motionile.engine.media.variants import UnsupportedImageError, decoded, encode_webp
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.audit import record as record_audit
from motionile.modules.media import runtime_asset_key, runtime_asset_preview_key
from motionile.modules.runtime_assets.domain import (
    EXTENSIONS,
    IMAGE_KINDS,
    PREVIEW_CONTENT_TYPE,
    PREVIEW_EXTENSION,
    RuntimeAssetKind,
    RuntimeAssetLimits,
)
from motionile.modules.runtime_assets.exceptions import (
    RuntimeAssetAttributionUnsupportedError,
    RuntimeAssetNotFoundError,
    RuntimeAssetRejectedError,
    RuntimeAssetSlugTakenError,
    RuntimeAssetTooLargeError,
    RuntimeAssetUpdateEmptyError,
)
from motionile.modules.runtime_assets.models import RuntimeAsset
from motionile.modules.runtime_assets.repository import (
    NewRuntimeAsset,
    RuntimeAssetFilter,
    RuntimeAssetStoreFactory,
    Transaction,
)
from motionile.modules.runtime_assets.schemas import RuntimeAssetFields, RuntimeAssetView
from motionile.modules.runtime_assets.validation import (
    PREVIEW_INVALID,
    ValidatedAsset,
    sniff_image_type,
    validate_asset,
)

EDITABLE_FIELDS: Final = frozenset(
    {"title", "description", "tags", "licence", "licence_url", "source_url", "author", "attribution_required"}
)
AUDIT_TARGET: Final = "runtime_asset"
PREVIEW_QUALITY: Final = 82
PROCESSING_TIMEOUT_SECONDS: Final = 30

logger = structlog.get_logger(__name__)


class RuntimeAssetScreen(Protocol):
    async def screen_file(self, actor_id: UUID, data: bytes) -> None: ...

    async def screen_image(self, actor_id: UUID, data: bytes, media_type: str) -> None: ...


@dataclass(frozen=True, slots=True)
class RuntimeAssetUpload:
    fields: RuntimeAssetFields
    content: bytes = field(repr=False)
    preview: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class RuntimeAssetListing:
    items: list[RuntimeAssetView]
    next_cursor: Cursor | None


@dataclass(frozen=True, slots=True)
class RuntimeAssetDeps:
    transaction: Transaction
    store: RuntimeAssetStoreFactory
    storage: Storage
    screen: RuntimeAssetScreen
    url_ttl: timedelta
    limits: RuntimeAssetLimits = field(default_factory=RuntimeAssetLimits)


async def single_chunk(data: bytes) -> AsyncIterator[bytes]:
    yield data


def preview_webp(data: bytes, max_side: int) -> bytes:
    try:
        image = decoded(data)
    except UnsupportedImageError:
        raise RuntimeAssetRejectedError("The preview image could not be read.", code=PREVIEW_INVALID) from None
    image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return encode_webp(image, PREVIEW_QUALITY)


async def build_preview(data: bytes, max_side: int) -> bytes:
    try:
        return await asyncio.wait_for(asyncio.to_thread(preview_webp, data, max_side), PROCESSING_TIMEOUT_SECONDS)
    except TimeoutError:
        raise RuntimeAssetRejectedError("The preview took too long to build.", code=PREVIEW_INVALID) from None


def hex_digest(row: RuntimeAsset) -> str:
    return bytes(row.sha256).hex()


class RuntimeAssetService:
    def __init__(self, deps: RuntimeAssetDeps) -> None:
        self._deps = deps

    @property
    def limits(self) -> RuntimeAssetLimits:
        return self._deps.limits

    async def upload(
        self, actor_id: UUID, upload: RuntimeAssetUpload, context: AuditContext | None = None
    ) -> RuntimeAssetView:
        fields = upload.fields
        await self._require_free_slug(fields.slug)
        too_large_preview = upload.preview is not None and len(upload.preview) > self.limits.max_preview_bytes
        if len(upload.content) > self.limits.max_asset_bytes or too_large_preview:
            raise RuntimeAssetTooLargeError
        validated = await self._screen_and_validate(actor_id, fields.kind, upload.content)
        preview = await self._preview_for(actor_id, fields.kind, upload)
        asset_id = new_id()
        storage_key = runtime_asset_key(asset_id, EXTENSIONS[validated.content_type])
        preview_key = runtime_asset_preview_key(asset_id, PREVIEW_EXTENSION) if preview is not None else None
        await self._store_objects(storage_key, validated.content_type, upload.content, preview_key, preview)
        row = NewRuntimeAsset(
            id=asset_id,
            kind=fields.kind,
            slug=fields.slug,
            title=fields.title,
            description=fields.description,
            tags=list(fields.tags),
            storage_key=storage_key,
            content_type=validated.content_type,
            size_bytes=len(upload.content),
            sha256=hashlib.sha256(upload.content).digest(),
            licence=fields.licence,
            licence_url=fields.licence_url,
            source_url=fields.source_url,
            author=fields.author,
            attribution_required=fields.attribution_required,
            enabled=False,
            preview_key=preview_key,
            metadata=dict(validated.facts),
            created_by=actor_id,
        )
        try:
            async with self._deps.transaction() as session:
                created = await self._deps.store(session).insert(row)
                created_metadata = {"slug": fields.slug, "kind": fields.kind, "licence": fields.licence}
                event = self._event(actor_id, "runtime_asset.created", asset_id, created_metadata)
                await record_audit(session, event, context)
        except IntegrityError:
            await self._discard(storage_key, preview_key)
            raise RuntimeAssetSlugTakenError from None
        return await self.view(created)

    async def get(self, asset_id: UUID) -> RuntimeAssetView:
        async with self._deps.transaction() as session:
            row = await self._require(session, asset_id)
        return await self.view(row)

    async def list_assets(
        self, asset_filter: RuntimeAssetFilter, cursor: Cursor | None, limit: int
    ) -> RuntimeAssetListing:
        async with self._deps.transaction() as session:
            rows = await self._deps.store(session).page(asset_filter, cursor, limit)
        shown = rows[:limit]
        next_cursor = Cursor(shown[-1].created_at, shown[-1].id) if len(rows) > limit and shown else None
        return RuntimeAssetListing([await self.view(row) for row in shown], next_cursor)

    async def update(
        self,
        actor_id: UUID,
        asset_id: UUID,
        changes: Mapping[str, Any],
        context: AuditContext | None = None,
    ) -> RuntimeAssetView:
        values = {name: value for name, value in changes.items() if name in EDITABLE_FIELDS}
        if not values:
            raise RuntimeAssetUpdateEmptyError
        async with self._deps.transaction() as session:
            current = await self._require(session, asset_id)
            if values.get("attribution_required") is True and current.enabled:
                raise RuntimeAssetAttributionUnsupportedError
            updated = await self._deps.store(session).update(asset_id, values)
            if updated is None:
                raise RuntimeAssetNotFoundError
            event = self._event(actor_id, "runtime_asset.updated", asset_id, {"fields": sorted(values)})
            await record_audit(session, event, context)
        return await self.view(updated)

    async def set_enabled(
        self, actor_id: UUID, asset_id: UUID, *, enabled: bool, context: AuditContext | None = None
    ) -> RuntimeAssetView:
        async with self._deps.transaction() as session:
            current = await self._require(session, asset_id)
            if current.enabled == enabled:
                return await self.view(current)
            if enabled and current.attribution_required:
                raise RuntimeAssetAttributionUnsupportedError
            updated = await self._deps.store(session).update(asset_id, {"enabled": enabled})
            if updated is None:
                raise RuntimeAssetNotFoundError
            action = "runtime_asset.enabled" if enabled else "runtime_asset.disabled"
            await record_audit(session, self._event(actor_id, action, asset_id, {"slug": updated.slug}), context)
        return await self.view(updated)

    async def view(self, row: RuntimeAsset) -> RuntimeAssetView:
        storage = self._deps.storage
        ttl = self._deps.url_ttl
        preview_url = (
            await storage.presigned_get_url(row.preview_key, expires_in=ttl) if row.preview_key is not None else None
        )
        filename = f"{row.slug}.{EXTENSIONS.get(row.content_type, 'bin')}"
        download_url = await storage.presigned_get_url(row.storage_key, expires_in=ttl, download_filename=filename)
        return RuntimeAssetView(
            id=row.id,
            kind=cast("RuntimeAssetKind", row.kind),
            slug=row.slug,
            title=row.title,
            description=row.description,
            tags=list(row.tags),
            content_type=row.content_type,
            size_bytes=row.size_bytes,
            sha256=hex_digest(row),
            licence=row.licence,
            licence_url=row.licence_url,
            source_url=row.source_url,
            author=row.author,
            attribution_required=row.attribution_required,
            enabled=row.enabled,
            preview_url=preview_url,
            download_url=download_url,
            metadata=dict(row.metadata_),
            created_by=row.created_by,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def _screen_and_validate(self, actor_id: UUID, kind: RuntimeAssetKind, data: bytes) -> ValidatedAsset:
        screen = self._deps.screen
        sniffed = sniff_image_type(data) if kind in IMAGE_KINDS else None
        if sniffed is not None:
            await screen.screen_image(actor_id, data, sniffed)
        else:
            await screen.screen_file(actor_id, data)
        validated = validate_asset(kind, data, self.limits)
        for image in validated.images:
            await screen.screen_image(actor_id, image.data, image.media_type)
        return validated

    async def _preview_for(self, actor_id: UUID, kind: RuntimeAssetKind, upload: RuntimeAssetUpload) -> bytes | None:
        max_side = self.limits.preview_max_side
        if upload.preview is not None:
            media_type = sniff_image_type(upload.preview)
            if media_type is None:
                raise RuntimeAssetRejectedError("The preview must be a PNG, JPEG or WebP image.", code=PREVIEW_INVALID)
            await self._deps.screen.screen_image(actor_id, upload.preview, media_type)
            return await build_preview(upload.preview, max_side)
        if kind in IMAGE_KINDS:
            return await build_preview(upload.content, max_side)
        return None

    async def _store_objects(
        self, storage_key: str, content_type: str, content: bytes, preview_key: str | None, preview: bytes | None
    ) -> None:
        storage = self._deps.storage
        await storage.put(storage_key, single_chunk(content), content_type=content_type)
        if preview_key is not None and preview is not None:
            try:
                await storage.put(preview_key, single_chunk(preview), content_type=PREVIEW_CONTENT_TYPE)
            except Exception:
                await self._discard(storage_key, None)
                raise

    async def _discard(self, storage_key: str, preview_key: str | None) -> None:
        for key in (storage_key, preview_key):
            if key is None:
                continue
            try:
                await self._deps.storage.delete(key)
            except Exception:
                logger.warning("runtime_assets.discard_failed", key=key)

    async def _require_free_slug(self, slug: str) -> None:
        async with self._deps.transaction() as session:
            if await self._deps.store(session).get_by_slug(slug) is not None:
                raise RuntimeAssetSlugTakenError

    async def _require(self, session: AsyncSession, asset_id: UUID) -> RuntimeAsset:
        row = await self._deps.store(session).get(asset_id)
        if row is None:
            raise RuntimeAssetNotFoundError
        return row

    @staticmethod
    def _event(actor_id: UUID, action: str, asset_id: UUID, metadata: dict[str, Any]) -> AuditEvent:
        return AuditEvent(
            action=action,
            actor_type=ActorType.ADMIN,
            actor_user_id=actor_id,
            target_type=AUDIT_TARGET,
            target_id=str(asset_id),
            metadata=metadata,
        )
