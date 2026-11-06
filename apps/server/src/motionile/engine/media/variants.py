import asyncio
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

from PIL import Image, ImageOps, UnidentifiedImageError

from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm.images import ImageFacts
from motionile.engine.media.types import MAX_MEDIA_PIXELS

WEBP_MEDIA_TYPE: Final = "image/webp"
PNG_MEDIA_TYPE: Final = "image/png"
ALLOWED_FORMATS: Final[Mapping[str, str]] = {"PNG": PNG_MEDIA_TYPE, "JPEG": "image/jpeg", "WEBP": WEBP_MEDIA_TYPE}
MAX_SOURCE_PIXELS: Final = 40_000_000
MAX_SOURCE_BYTES: Final = 40 * 1024 * 1024
VARIANT_SIZES: Final[Mapping[AspectName, tuple[int, int]]] = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
}
ASPECT_RATIOS: Final[Mapping[AspectName, tuple[int, int]]] = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1)}
DEFAULT_WEBP_QUALITY: Final = 85
WEBP_METHOD: Final = 4
SCREEN_MAX_SIDE: Final = 512
ALPHA_MODES: Final = frozenset({"RGBA", "LA", "PA", "RGBa", "La"})


class UnsupportedImageError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Still:
    data: bytes = field(repr=False)
    width: int
    height: int
    media_type: str = WEBP_MEDIA_TYPE


def opened(data: bytes) -> Image.Image:
    if not data or len(data) > MAX_SOURCE_BYTES:
        raise UnsupportedImageError("the image is empty or too large")
    try:
        image = Image.open(io.BytesIO(data))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError):
        raise UnsupportedImageError("the image could not be read") from None
    width, height = image.size
    if image.format not in ALLOWED_FORMATS:
        image.close()
        raise UnsupportedImageError("the image format is not allowed")
    if not (0 < width <= MAX_MEDIA_PIXELS and 0 < height <= MAX_MEDIA_PIXELS) or width * height > MAX_SOURCE_PIXELS:
        image.close()
        raise UnsupportedImageError("the image dimensions are out of bounds")
    return image


def inspect_image(data: bytes) -> ImageFacts:
    with opened(data) as image:
        width, height = image.size
        return ImageFacts(media_type=ALLOWED_FORMATS[str(image.format)], width=width, height=height)


def decoded(data: bytes) -> Image.Image:
    with opened(data) as image:
        try:
            image.load()
            upright = ImageOps.exif_transpose(image)
        except (OSError, ValueError, Image.DecompressionBombError):
            raise UnsupportedImageError("the image could not be decoded") from None
        has_alpha = upright.mode in ALPHA_MODES or "transparency" in upright.info
        converted = upright.convert("RGBA" if has_alpha else "RGB")
    converted.info = {}
    return converted


def cover_box(width: int, height: int, aspect: AspectName) -> tuple[int, int, int, int]:
    ratio_width, ratio_height = ASPECT_RATIOS[aspect]
    if width * ratio_height > height * ratio_width:
        crop_width = height * ratio_width // ratio_height
        left = (width - crop_width) // 2
        return left, 0, left + crop_width, height
    crop_height = width * ratio_height // ratio_width
    top = (height - crop_height) // 2
    return 0, top, width, top + crop_height


def fitted_size(width: int, height: int, aspect: AspectName) -> tuple[int, int]:
    max_width, max_height = VARIANT_SIZES[aspect]
    if width <= max_width and height <= max_height:
        return width, height
    scale = min(max_width / width, max_height / height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def encode_webp(image: Image.Image, quality: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=quality, method=WEBP_METHOD)
    return buffer.getvalue()


def render_variant(image: Image.Image, aspect: AspectName, quality: int) -> Still:
    box = cover_box(image.width, image.height, aspect)
    cropped = image.crop(box)
    size = fitted_size(cropped.width, cropped.height, aspect)
    resized = cropped if size == cropped.size else cropped.resize(size, Image.Resampling.LANCZOS)
    resized.info = {}
    return Still(data=encode_webp(resized, quality), width=resized.width, height=resized.height)


def build_variants(
    data: bytes, aspects: Sequence[AspectName], *, quality: int = DEFAULT_WEBP_QUALITY
) -> dict[AspectName, Still]:
    image = decoded(data)
    return {aspect: render_variant(image, aspect, quality) for aspect in dict.fromkeys(aspects)}


async def build_variants_async(
    data: bytes, aspects: Sequence[AspectName], *, quality: int = DEFAULT_WEBP_QUALITY
) -> dict[AspectName, Still]:
    return await asyncio.to_thread(build_variants, data, aspects, quality=quality)


def screening_png(data: bytes, *, max_side: int = SCREEN_MAX_SIDE) -> bytes:
    image = decoded(data).convert("RGB")
    image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


async def screening_png_async(data: bytes, *, max_side: int = SCREEN_MAX_SIDE) -> bytes:
    return await asyncio.to_thread(screening_png, data, max_side=max_side)
