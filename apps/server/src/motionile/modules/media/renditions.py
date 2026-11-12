from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

import structlog
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.media import AssetProvenance, MediaSource
from motionile.engine.provenance.disclosure import compute_disclosure
from motionile.engine.provenance.manifest import (
    MAX_INGREDIENTS,
    SIGNABLE_MEDIA_TYPES,
    Ingredient,
    IngredientMetadataKey,
)
from motionile.engine.provenance.types import AiDisclosure, DisclosureInputs
from motionile.engine.provenance.verify import TrustLevel
from motionile.modules.media.assets import AssetView
from motionile.modules.media.domain import AssetKind, AssetStatus
from motionile.modules.media.models import Asset, Rendition
from motionile.modules.media.schemas import MusicTrackView

VERIFIED: Final = "verified"
SEQUENCE_KINDS: Final = frozenset({AssetKind.SCENE_SEQUENCE.value})
SOURCE_TITLES: Final = {
    MediaSource.GENERATED: "Generated scene image",
    MediaSource.STOCK: "Licensed stock media",
    MediaSource.USER_UPLOAD: "Uploaded scene media",
    MediaSource.RENDERED: "Rendered scene media",
}

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ContentCredentials:
    manifest_sha256: bytes
    trust: TrustLevel
    signed_at: datetime


@dataclass(frozen=True, slots=True)
class IngredientSource:
    ingredient: Ingredient
    storage_key: str
    photographic_generated: bool = False
    generated_clip: bool = False


def apply_credentials(rendition: Rendition, credentials: ContentCredentials) -> None:
    rendition.c2pa_status = VERIFIED
    rendition.c2pa_trust = credentials.trust.value
    rendition.c2pa_manifest_sha256 = credentials.manifest_sha256
    rendition.c2pa_signed_at = credentials.signed_at


def provenance_of(asset: Asset) -> AssetProvenance | None:
    if asset.provenance is None:
        return None
    try:
        return AssetProvenance.model_validate(asset.provenance)
    except ValidationError:
        logger.warning("media.provenance_unreadable", asset_id=str(asset.id))
        return None


def ingredient_metadata(asset_id: UUID, provenance: AssetProvenance) -> dict[IngredientMetadataKey, str]:
    values: dict[IngredientMetadataKey, str | None] = {
        IngredientMetadataKey.ASSET_ID: str(asset_id),
        IngredientMetadataKey.SOURCE: provenance.source.value,
        IngredientMetadataKey.PROVIDER: provenance.provider,
        IngredientMetadataKey.MODEL: provenance.model,
        IngredientMetadataKey.STOCK_ID: provenance.stock_id,
        IngredientMetadataKey.PAGE_URL: provenance.page_url,
        IngredientMetadataKey.LICENSE_NAME: provenance.license_name,
        IngredientMetadataKey.LICENSE_URL: provenance.license_url,
        IngredientMetadataKey.ATTRIBUTION: provenance.attribution_text,
        IngredientMetadataKey.AUTHOR_NAME: provenance.author_name,
        IngredientMetadataKey.AUTHOR_URL: provenance.author_url,
    }
    return {key: value for key, value in values.items() if value}


def ingredient_file(asset: Asset, original: Asset | None) -> Asset | None:
    for candidate in (original, asset):
        if candidate is not None and candidate.content_type in SIGNABLE_MEDIA_TYPES:
            return candidate
    return None


def scene_ingredient(position: int, asset: Asset, original: Asset | None) -> IngredientSource | None:
    provenance = provenance_of(asset)
    chosen = ingredient_file(asset, original)
    if provenance is None or chosen is None:
        return None
    generated = provenance.source is MediaSource.GENERATED
    sequence = asset.kind in SEQUENCE_KINDS
    return IngredientSource(
        ingredient=Ingredient(
            label=f"scene-media-{position}",
            title=SOURCE_TITLES[provenance.source],
            media_type=chosen.content_type,
            generated=generated,
            metadata=ingredient_metadata(asset.id, provenance),
        ),
        storage_key=chosen.storage_key,
        photographic_generated=generated and provenance.photographic and not sequence,
        generated_clip=generated and sequence,
    )


async def owned_ready_assets(session: AsyncSession, owner_id: UUID, asset_ids: Sequence[UUID]) -> dict[UUID, Asset]:
    if not asset_ids:
        return {}
    statement = select(Asset).where(
        Asset.id.in_(list(asset_ids)),
        Asset.owner_user_id == owner_id,
        Asset.status == AssetStatus.READY.value,
    )
    return {asset.id: asset for asset in await session.scalars(statement)}


async def scene_media_ingredients(
    session: AsyncSession, owner_id: UUID, asset_ids: Sequence[UUID]
) -> list[IngredientSource]:
    unique = list(dict.fromkeys(asset_ids))[:MAX_INGREDIENTS]
    assets = await owned_ready_assets(session, owner_id, unique)
    originals_wanted: list[UUID] = []
    for asset in assets.values():
        provenance = provenance_of(asset)
        if provenance is not None and provenance.original_asset_id is not None:
            originals_wanted.append(provenance.original_asset_id)
    originals = await owned_ready_assets(session, owner_id, originals_wanted)
    sources: list[IngredientSource] = []
    for asset_id in unique:
        asset = assets.get(asset_id)
        if asset is None:
            continue
        provenance = provenance_of(asset)
        original_id = provenance.original_asset_id if provenance is not None else None
        source = scene_ingredient(len(sources) + 1, asset, originals.get(original_id) if original_id else None)
        if source is not None:
            sources.append(source)
    return sources


def music_ingredient(track: MusicTrackView, audio: AssetView) -> IngredientSource | None:
    if audio.content_type not in SIGNABLE_MEDIA_TYPES:
        return None
    metadata = {
        IngredientMetadataKey.TRACK_ID: str(track.id),
        IngredientMetadataKey.SOURCE: "licensed_music",
        IngredientMetadataKey.LICENSE_NAME: track.license_name,
        IngredientMetadataKey.LICENSE_URL: track.license_url,
    }
    if track.attribution_text:
        metadata[IngredientMetadataKey.ATTRIBUTION] = track.attribution_text
    return IngredientSource(
        ingredient=Ingredient(
            label="music",
            title="Licensed music track",
            media_type=audio.content_type,
            generated=False,
            metadata=metadata,
        ),
        storage_key=audio.storage_key,
    )


def render_disclosure(sources: Sequence[IngredientSource], *, cloned_voice: bool) -> AiDisclosure:
    return compute_disclosure(
        DisclosureInputs(
            photographic_generated_images=sum(1 for source in sources if source.photographic_generated),
            generated_clips=sum(1 for source in sources if source.generated_clip),
            cloned_voice=cloned_voice,
        )
    )
