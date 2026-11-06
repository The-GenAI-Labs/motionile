import io
import struct
import zlib

import pytest
from PIL import Image

from motionile.engine.brand.raster import (
    DISPLAY_SIDE,
    THUMBNAIL_SIDE,
    LogoImageError,
    png_dimensions,
    png_renditions,
    svg_renditions,
)
from motionile.engine.brand.svg_sanitize import sanitize_svg


def png_of(width: int, height: int, colour: tuple[int, int, int, int] = (200, 30, 30, 255)) -> bytes:
    output = io.BytesIO()
    Image.new("RGBA", (width, height), colour).save(output, format="PNG")
    return output.getvalue()


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def with_chunk_after_header(data: bytes, extra: bytes) -> bytes:
    header_end = 8 + 12 + 13
    return data[:header_end] + extra + data[header_end:]


def reason_of(data: bytes) -> str:
    with pytest.raises(LogoImageError) as raised:
        png_renditions(data)
    return raised.value.reason


def test_a_large_png_is_reduced_to_display_and_thumbnail_sizes() -> None:
    renditions = png_renditions(png_of(2000, 1000))
    assert (renditions.display.width, renditions.display.height) == (DISPLAY_SIDE, DISPLAY_SIDE // 2)
    assert (renditions.thumbnail.width, renditions.thumbnail.height) == (THUMBNAIL_SIDE, THUMBNAIL_SIDE // 2)
    with Image.open(io.BytesIO(renditions.display.png)) as image:
        assert image.format == "PNG"
        assert image.mode == "RGBA"


def test_a_small_png_is_never_upscaled() -> None:
    renditions = png_renditions(png_of(200, 100))
    assert (renditions.display.width, renditions.display.height) == (200, 100)


def test_metadata_chunks_are_not_carried_over() -> None:
    tagged = with_chunk_after_header(png_of(64, 64), chunk(b"tEXt", b"Comment\x00secret"))
    renditions = png_renditions(tagged)
    assert b"secret" not in renditions.display.png


def test_trailing_bytes_after_the_end_chunk_are_a_polyglot() -> None:
    assert reason_of(png_of(64, 64) + b"<script>alert(1)</script>") == "logo_polyglot"


def test_animated_pngs_are_refused() -> None:
    animated = with_chunk_after_header(png_of(64, 64), chunk(b"acTL", struct.pack(">II", 2, 0)))
    assert reason_of(animated) == "logo_animated"


def test_dimension_limits_are_read_from_the_header_before_decoding() -> None:
    header = struct.pack(">IIBBBBB", 50_000, 50_000, 8, 6, 0, 0, 0)
    huge = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IEND", b"")
    assert png_dimensions(huge) == (50_000, 50_000)
    assert reason_of(huge) == "logo_dimensions_too_large"
    assert reason_of(png_of(8, 8)) == "logo_dimensions_too_small"


def test_non_png_bytes_are_invalid() -> None:
    assert reason_of(b"GIF89a....") == "logo_invalid"
    truncated = png_of(64, 64)[:-20]
    assert reason_of(truncated) == "logo_invalid"


def test_a_sanitized_svg_is_rasterized_to_the_display_size() -> None:
    svg = sanitize_svg(
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
        b'<rect width="200" height="100" fill="#0a7"/></svg>'
    )
    renditions = svg_renditions(svg)
    assert (renditions.display.width, renditions.display.height) == (DISPLAY_SIDE, DISPLAY_SIDE // 2)
    with Image.open(io.BytesIO(renditions.display.png)) as image:
        assert image.convert("RGBA").getpixel((10, 10)) == (0, 170, 119, 255)
