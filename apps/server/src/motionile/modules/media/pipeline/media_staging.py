from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from uuid import UUID

from motionile.engine.brand import BrandTokens
from motionile.engine.media import SceneAssetRef
from motionile.engine.render.media import (
    LOGO_VARIANT,
    RenderMedia,
    RenderMediaError,
    StagedFile,
    StagedImage,
    StagedSequence,
)
from motionile.modules.media.assets import AssetService, AssetView
from motionile.modules.media.domain import AssetKind, AssetStatus
from motionile.modules.media.exceptions import AssetNotFoundError
from motionile.modules.media.pipeline.workspace import Workspace
from motionile.modules.media.ports import Transaction
from motionile.modules.media.render_options import RenderChoices

MEDIA_FOLDER: Final = "media"
IMAGE_KINDS: Final = frozenset({AssetKind.SCENE_IMAGE, AssetKind.IMAGE})
SEQUENCE_KINDS: Final = frozenset({AssetKind.SCENE_SEQUENCE})
LOGO_KINDS: Final = frozenset({AssetKind.LOGO})
EXTENSIONS: Final[Mapping[str, str]] = {"image/webp": "webp", "image/png": "png", "image/jpeg": "jpg"}
SEQUENCE_CONTENT_TYPE: Final = "image/webp"


class MediaStagingError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def aspect_variant(aspect: str) -> str:
    return aspect.replace(":", "x")


@dataclass(frozen=True, slots=True)
class MediaStager:
    transaction: Transaction
    assets: AssetService
    workspace: Workspace
    owner_id: UUID

    async def _views(self, identifiers: Sequence[UUID]) -> dict[UUID, AssetView]:
        views: dict[UUID, AssetView] = {}
        async with self.transaction() as session:
            for identifier in dict.fromkeys(identifiers):
                try:
                    views[identifier] = await self.assets.get(session, self.owner_id, identifier)
                except AssetNotFoundError:
                    raise MediaStagingError(f"Media asset {identifier} is not available to this render") from None
        return views

    def _require(self, view: AssetView, kinds: frozenset[AssetKind], *, raster: bool = True) -> None:
        if view.status is not AssetStatus.READY or view.kind not in kinds:
            raise MediaStagingError(f"Media asset {view.id} is not a ready {', '.join(sorted(kinds))} asset")
        if raster and view.content_type not in EXTENSIONS:
            raise MediaStagingError(f"Media asset {view.id} is {view.content_type}, not WebP, PNG or JPEG")

    async def _fetch(self, view: AssetView, name: str, content_type: str) -> StagedFile:
        extension = EXTENSIONS.get(content_type, "bin")
        destination: Path = self.workspace.path(MEDIA_FOLDER, str(view.id), f"{name}.{extension}")
        await self.workspace.fetch(view.storage_key, destination)
        return StagedFile(destination, content_type)

    async def _image(self, reference: SceneAssetRef, views: Mapping[UUID, AssetView]) -> StagedImage:
        variants: dict[str, StagedFile] = {}
        width = height = 0
        for aspect, variant_id in sorted(reference.variants.items()):
            view = views[variant_id]
            self._require(view, IMAGE_KINDS)
            variants[aspect_variant(aspect)] = await self._fetch(view, aspect_variant(aspect), view.content_type)
            width, height = width or (view.width or 0), height or (view.height or 0)
        return StagedImage(
            reference.asset_id, reference.role, reference.alt_text, max(width, 1), max(height, 1), variants
        )

    async def _sequence(self, reference: SceneAssetRef, view: AssetView) -> StagedSequence:
        self._require(view, SEQUENCE_KINDS, raster=False)
        if reference.fps is None or reference.frame_count is None or reference.duration_ms is None:
            raise MediaStagingError(f"Sequence {reference.asset_id} has no frame timing")
        return StagedSequence(
            asset_id=reference.asset_id,
            role=reference.role,
            alt_text=reference.alt_text,
            width=view.width or 1,
            height=view.height or 1,
            fps=reference.fps,
            frame_count=reference.frame_count,
            duration_ms=reference.duration_ms,
            file=await self._fetch(view, "frames", SEQUENCE_CONTENT_TYPE),
        )

    async def _logo(self, brand: BrandTokens, views: Mapping[UUID, AssetView]) -> StagedImage | None:
        if brand.logo is None:
            return None
        view = views[brand.logo.asset_id]
        self._require(view, LOGO_KINDS)
        staged = await self._fetch(view, LOGO_VARIANT, view.content_type)
        return StagedImage(brand.logo.asset_id, "logo", "", brand.logo.width, brand.logo.height, {LOGO_VARIANT: staged})

    async def stage(self, render_id: UUID, options: RenderChoices) -> RenderMedia | None:
        brand = options.brand_tokens
        if brand is None and not options.assets:
            return None
        identifiers: list[UUID] = []
        for reference in options.assets:
            identifiers.extend(reference.variants.values() if reference.kind == "image" else [reference.asset_id])
        if brand is not None and brand.logo is not None:
            identifiers.append(brand.logo.asset_id)
        views = await self._views(identifiers)
        images: dict[UUID, StagedImage] = {}
        sequences: dict[UUID, StagedSequence] = {}
        for reference in options.assets:
            if reference.kind == "image":
                images[reference.asset_id] = await self._image(reference, views)
            else:
                sequences[reference.asset_id] = await self._sequence(reference, views[reference.asset_id])
        if brand is not None:
            logo = await self._logo(brand, views)
            if logo is not None:
                images[logo.asset_id] = logo
        lines = tuple(options.brand.credits) if options.brand is not None else ()
        try:
            media = RenderMedia(render_id, brand, lines, images, sequences)
            await media.verify()
        except RenderMediaError as error:
            raise MediaStagingError(error.message) from error
        return media
