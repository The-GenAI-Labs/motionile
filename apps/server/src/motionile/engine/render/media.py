import asyncio
import re
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal
from urllib.parse import unquote, urlsplit
from uuid import UUID

from motionile.engine.brand import BrandTokens
from motionile.engine.render.models import RenderEngineError
from motionile.engine.render.runtime import ASSET_BASE_PATH, CACHE_CONTROL, is_runtime_authority

BRAND_INTRO_SCENE_ID: Final = "brand-intro"
BRAND_OUTRO_SCENE_ID: Final = "brand-outro"
RESERVED_SCENE_IDS: Final = frozenset({BRAND_INTRO_SCENE_ID, BRAND_OUTRO_SCENE_ID})
LOGO_VARIANT: Final = "original"
FRAME_VARIANT_PREFIX: Final = "frame-"
ASPECT_VARIANTS: Final = ("16x9", "9x16", "1x1")
IMAGE_VARIANTS: Final = frozenset({*ASPECT_VARIANTS, LOGO_VARIANT})
STAGED_CONTENT_TYPES: Final = frozenset({"image/webp", "image/png", "image/jpeg"})
RIFF_HEADER_BYTES: Final = 12
WEBP_FOURCC_BYTES: Final = 4
ASSET_PATH_SEGMENTS: Final = 3
MAX_SEQUENCE_BYTES: Final = 256 * 1024 * 1024
MAX_IMAGE_BYTES: Final = 32 * 1024 * 1024
MAX_STAGED_ASSETS: Final = 32
MAX_CREDITS: Final = 12
MAX_CREDIT_CHARS: Final = 160
FRAME_VARIANT_PATTERN: Final = re.compile(r"^frame-(0|[1-9][0-9]{0,4})$")
CANONICAL_UUID_PATTERN: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

type StagedRole = Literal["background", "illustration", "photo", "b-roll", "icon", "logo"]


class RenderMediaError(RenderEngineError):
    code = "render_media_invalid"


@dataclass(frozen=True, slots=True)
class StagedFile:
    path: Path
    content_type: str

    def __post_init__(self) -> None:
        if self.content_type not in STAGED_CONTENT_TYPES:
            raise RenderMediaError(f"Staged media must be WebP, PNG or JPEG, not {self.content_type}")


@dataclass(frozen=True, slots=True)
class StagedImage:
    asset_id: UUID
    role: StagedRole
    alt_text: str
    width: int
    height: int
    variants: Mapping[str, StagedFile]

    def __post_init__(self) -> None:
        if not self.variants:
            raise RenderMediaError(f"Image {self.asset_id} has no staged variant")
        unknown = sorted(set(self.variants) - IMAGE_VARIANTS)
        if unknown:
            raise RenderMediaError(f"Image {self.asset_id} has unknown variants: {', '.join(unknown)}")
        if self.width < 1 or self.height < 1:
            raise RenderMediaError(f"Image {self.asset_id} has no size")


@dataclass(frozen=True, slots=True)
class StagedSequence:
    asset_id: UUID
    role: StagedRole
    alt_text: str
    width: int
    height: int
    fps: int
    frame_count: int
    duration_ms: int
    file: StagedFile

    def __post_init__(self) -> None:
        if self.fps < 1 or self.frame_count < 1 or self.duration_ms < 1:
            raise RenderMediaError(f"Sequence {self.asset_id} has no frame timing")
        if self.file.content_type != "image/webp":
            raise RenderMediaError(f"Sequence {self.asset_id} must be a WebP frame stream")


@dataclass(frozen=True, slots=True)
class ServedMedia:
    body: bytes
    content_type: str

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Content-Type": self.content_type,
            "Cache-Control": CACHE_CONTROL,
            "Cross-Origin-Resource-Policy": "cross-origin",
            "Access-Control-Allow-Origin": "*",
            "X-Content-Type-Options": "nosniff",
        }


@dataclass(frozen=True, slots=True)
class AssetRequest:
    render_id: str
    asset_id: str
    variant: str


def split_webp_frames(data: bytes) -> tuple[tuple[int, int], ...]:
    frames: list[tuple[int, int]] = []
    offset = 0
    total = len(data)
    while offset < total:
        if total - offset < RIFF_HEADER_BYTES:
            raise RenderMediaError("The frame stream ends inside a RIFF header")
        if data[offset : offset + 4] != b"RIFF" or data[offset + 8 : offset + 12] != b"WEBP":
            raise RenderMediaError(f"The frame stream has no WebP frame at byte {offset}")
        (size,) = struct.unpack("<I", data[offset + 4 : offset + 8])
        end = offset + 8 + size
        if size < WEBP_FOURCC_BYTES or end > total:
            raise RenderMediaError(f"The WebP frame at byte {offset} is truncated")
        frames.append((offset, end))
        offset = end
    return tuple(frames)


def parse_asset_url(url: str) -> AssetRequest | None:
    if not is_runtime_authority(url):
        return None
    parts = urlsplit(url)
    if not parts.path.startswith(ASSET_BASE_PATH) or parts.query or parts.fragment:
        return None
    segments = parts.path.removeprefix(ASSET_BASE_PATH).split("/")
    if len(segments) != ASSET_PATH_SEGMENTS:
        return None
    render_id, asset_id, variant = (unquote(segment) for segment in segments)
    if not (CANONICAL_UUID_PATTERN.match(render_id) and CANONICAL_UUID_PATTERN.match(asset_id)):
        return None
    return AssetRequest(render_id, asset_id, variant)


def is_asset_url(url: str) -> bool:
    return is_runtime_authority(url) and urlsplit(url).path.startswith(ASSET_BASE_PATH)


def frame_number(variant: str) -> int | None:
    found = FRAME_VARIANT_PATTERN.match(variant)
    return int(found.group(1)) if found else None


def bounded_credits(lines: Sequence[str]) -> tuple[str, ...]:
    cleaned = (" ".join(line.split())[:MAX_CREDIT_CHARS] for line in lines[:MAX_CREDITS])
    return tuple(line for line in cleaned if line)


@dataclass
class RenderMedia:
    render_id: UUID
    brand: BrandTokens | None = None
    credits: tuple[str, ...] = ()
    images: Mapping[UUID, StagedImage] = field(default_factory=dict[UUID, StagedImage])
    sequences: Mapping[UUID, StagedSequence] = field(default_factory=dict[UUID, StagedSequence])
    _bodies: dict[Path, bytes] = field(default_factory=dict[Path, bytes], init=False, repr=False)
    _frames: dict[UUID, tuple[tuple[int, int], ...]] = field(
        default_factory=dict[UUID, tuple[tuple[int, int], ...]], init=False, repr=False
    )

    def __post_init__(self) -> None:
        if len(self.images) + len(self.sequences) > MAX_STAGED_ASSETS:
            raise RenderMediaError(f"A render may stage at most {MAX_STAGED_ASSETS} media assets")
        if set(self.images) & set(self.sequences):
            raise RenderMediaError("An asset is staged both as an image and as a sequence")
        logo = self.logo
        if self.brand is not None and self.brand.logo is not None and logo is None:
            raise RenderMediaError("The brand logo is not staged")
        self.credits = bounded_credits(self.credits)

    @property
    def logo(self) -> StagedImage | None:
        if self.brand is None or self.brand.logo is None:
            return None
        staged = self.images.get(self.brand.logo.asset_id)
        return staged if staged is not None and LOGO_VARIANT in staged.variants else None

    @property
    def asset_ids(self) -> frozenset[UUID]:
        return frozenset(self.images) | frozenset(self.sequences)

    def brand_payload(self) -> dict[str, Any] | None:
        if self.brand is None:
            return None
        return {**self.brand.model_dump(mode="json", by_alias=True), "credits": list(self.credits)}

    def media_payload(self) -> dict[str, Any]:
        assets: dict[str, dict[str, Any]] = {}
        logo = self.logo
        for image in self.images.values():
            if logo is not None and image.asset_id == logo.asset_id:
                continue
            assets[str(image.asset_id)] = {
                "kind": "image",
                "role": image.role,
                "altText": image.alt_text,
                "width": image.width,
                "height": image.height,
                "variants": sorted(image.variants),
            }
        for sequence in self.sequences.values():
            assets[str(sequence.asset_id)] = {
                "kind": "sequence",
                "role": sequence.role,
                "altText": sequence.alt_text,
                "width": sequence.width,
                "height": sequence.height,
                "fps": sequence.fps,
                "frameCount": sequence.frame_count,
                "durationMs": sequence.duration_ms,
            }
        return {
            "renderId": str(self.render_id),
            "assets": assets,
            "logo": None
            if logo is None
            else {"assetId": str(logo.asset_id), "variant": LOGO_VARIANT, "width": logo.width, "height": logo.height},
        }

    async def _body(self, staged: StagedFile, limit: int) -> bytes:
        body = self._bodies.get(staged.path)
        if body is None:
            size = (await asyncio.to_thread(staged.path.stat)).st_size
            if size > limit:
                raise RenderMediaError(f"Staged media {staged.path.name} is larger than {limit} bytes")
            body = await asyncio.to_thread(staged.path.read_bytes)
            self._bodies[staged.path] = body
        return body

    async def frame_offsets(self, sequence: StagedSequence) -> tuple[tuple[int, int], ...]:
        offsets = self._frames.get(sequence.asset_id)
        if offsets is None:
            offsets = split_webp_frames(await self._body(sequence.file, MAX_SEQUENCE_BYTES))
            if len(offsets) != sequence.frame_count:
                raise RenderMediaError(
                    f"Sequence {sequence.asset_id} holds {len(offsets)} frames, not {sequence.frame_count}"
                )
            self._frames[sequence.asset_id] = offsets
        return offsets

    async def verify(self) -> None:
        for image in self.images.values():
            for staged in image.variants.values():
                await self._body(staged, MAX_IMAGE_BYTES)
        for sequence in self.sequences.values():
            await self.frame_offsets(sequence)

    async def serve(self, request: AssetRequest) -> ServedMedia | None:
        if request.render_id != str(self.render_id):
            return None
        try:
            asset_id = UUID(request.asset_id)
        except ValueError:
            return None
        image = self.images.get(asset_id)
        if image is not None:
            staged = image.variants.get(request.variant)
            if staged is None:
                return None
            return ServedMedia(await self._body(staged, MAX_IMAGE_BYTES), staged.content_type)
        sequence = self.sequences.get(asset_id)
        index = frame_number(request.variant)
        if sequence is None or index is None or index >= sequence.frame_count:
            return None
        offsets = await self.frame_offsets(sequence)
        start, end = offsets[index]
        body = await self._body(sequence.file, MAX_SEQUENCE_BYTES)
        return ServedMedia(body[start:end], sequence.file.content_type)
