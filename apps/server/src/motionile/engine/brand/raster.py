import io
import math
from dataclasses import dataclass
from typing import Final

import resvg_py
from PIL import Image, UnidentifiedImageError

from motionile.engine.brand.svg_sanitize import SanitizedSvg

PNG_SIGNATURE: Final = b"\x89PNG\r\n\x1a\n"
CHUNK_OVERHEAD: Final = 12
IHDR_END: Final = len(PNG_SIGNATURE) + CHUNK_OVERHEAD + 13
ANIMATION_CHUNKS: Final = frozenset({b"acTL", b"fcTL", b"fdAT"})
MAX_LOGO_SIDE: Final = 4096
MIN_LOGO_SIDE: Final = 16
DISPLAY_SIDE: Final = 1024
THUMBNAIL_SIDE: Final = 256
PNG_COMPRESSION: Final = 9


class LogoImageError(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class RasterLogo:
    png: bytes
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class LogoRenditions:
    display: RasterLogo
    thumbnail: RasterLogo


def png_dimensions(data: bytes) -> tuple[int, int]:
    if not data.startswith(PNG_SIGNATURE) or len(data) < IHDR_END:
        raise LogoImageError("logo_invalid")
    offset = len(PNG_SIGNATURE)
    first = True
    width = height = 0
    while offset + CHUNK_OVERHEAD <= len(data):
        length = int.from_bytes(data[offset : offset + 4], "big")
        kind = data[offset + 4 : offset + 8]
        body = data[offset + 8 : offset + 8 + length]
        offset += length + CHUNK_OVERHEAD
        if offset > len(data):
            raise LogoImageError("logo_invalid")
        if first:
            if kind != b"IHDR":
                raise LogoImageError("logo_invalid")
            width, height = int.from_bytes(body[0:4], "big"), int.from_bytes(body[4:8], "big")
            first = False
        if kind in ANIMATION_CHUNKS:
            raise LogoImageError("logo_animated")
        if kind == b"IEND":
            if offset != len(data):
                raise LogoImageError("logo_polyglot")
            return width, height
    raise LogoImageError("logo_invalid")


def require_side_limits(width: int, height: int) -> None:
    if width > MAX_LOGO_SIDE or height > MAX_LOGO_SIDE:
        raise LogoImageError("logo_dimensions_too_large")
    if width < MIN_LOGO_SIDE or height < MIN_LOGO_SIDE:
        raise LogoImageError("logo_dimensions_too_small")


def fitted(width: int, height: int, side: int) -> tuple[int, int]:
    longest = max(width, height)
    if longest <= side:
        return width, height
    scale = side / longest
    return max(round(width * scale), 1), max(round(height * scale), 1)


def encode_png(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=False, compress_level=PNG_COMPRESSION)
    return output.getvalue()


def resized(image: Image.Image, side: int) -> RasterLogo:
    width, height = fitted(image.width, image.height, side)
    scaled = image if (width, height) == image.size else image.resize((width, height), Image.Resampling.LANCZOS)
    return RasterLogo(encode_png(scaled), width, height)


def decode_png(data: bytes) -> Image.Image:
    width, height = png_dimensions(data)
    require_side_limits(width, height)
    try:
        with Image.open(io.BytesIO(data), formats=("PNG",)) as probe:
            probe.verify()
        with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
            if getattr(image, "n_frames", 1) != 1:
                raise LogoImageError("logo_animated")
            image.load()
            return image.convert("RGBA")
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise LogoImageError("logo_invalid") from error


def renditions_of(image: Image.Image) -> LogoRenditions:
    return LogoRenditions(resized(image, DISPLAY_SIDE), resized(image, THUMBNAIL_SIDE))


def png_renditions(data: bytes) -> LogoRenditions:
    return renditions_of(decode_png(data))


def raster_size(svg: SanitizedSvg, side: int) -> tuple[int, int]:
    scale = side / max(svg.width, svg.height)
    return max(math.floor(svg.width * scale), 1), max(math.floor(svg.height * scale), 1)


def rasterize_svg(svg: SanitizedSvg, side: int = DISPLAY_SIDE) -> Image.Image:
    width, height = raster_size(svg, side)
    try:
        rendered = bytes(
            resvg_py.svg_to_bytes(svg_string=svg.markup, width=width, height=height, skip_system_fonts=True)
        )
    except (ValueError, RuntimeError, OSError) as error:
        raise LogoImageError("logo_invalid") from error
    return decode_png(rendered)


def svg_renditions(svg: SanitizedSvg) -> LogoRenditions:
    return renditions_of(rasterize_svg(svg))
