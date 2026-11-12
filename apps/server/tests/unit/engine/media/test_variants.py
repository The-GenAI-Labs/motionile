import io

import pytest
from PIL import Image

from motionile.engine.ai.job_options import AspectName
from motionile.engine.media.variants import (
    UnsupportedImageError,
    build_variants,
    build_variants_async,
    cover_box,
    fitted_size,
    inspect_image,
    screening_png,
)


def encoded(width: int, height: int, image_format: str = "PNG", mode: str = "RGB") -> bytes:
    buffer = io.BytesIO()
    colour: tuple[int, ...] = (200, 40, 40) if mode == "RGB" else (200, 40, 40, 120)
    Image.new(mode, (width, height), colour).save(buffer, format=image_format)
    return buffer.getvalue()


def test_inspect_reports_the_format_and_size() -> None:
    facts = inspect_image(encoded(320, 200, "JPEG"))

    assert (facts.media_type, facts.width, facts.height) == ("image/jpeg", 320, 200)


@pytest.mark.parametrize("data", [b"", b"not an image", encoded(10, 10, "GIF"), encoded(10, 10, "BMP")])
def test_unreadable_or_disallowed_images_are_refused(data: bytes) -> None:
    with pytest.raises(UnsupportedImageError):
        inspect_image(data)


def test_images_beyond_the_pixel_bound_are_refused() -> None:
    with pytest.raises(UnsupportedImageError):
        inspect_image(encoded(20_001, 1))


@pytest.mark.parametrize(
    ("size", "aspect", "box"),
    [
        ((1920, 1080), "16:9", (0, 0, 1920, 1080)),
        ((1024, 1024), "16:9", (0, 224, 1024, 800)),
        ((1024, 1024), "9:16", (224, 0, 800, 1024)),
        ((1536, 864), "1:1", (336, 0, 1200, 864)),
    ],
)
def test_cover_box_crops_the_centre_to_the_aspect(
    size: tuple[int, int], aspect: AspectName, box: tuple[int, int, int, int]
) -> None:
    assert cover_box(size[0], size[1], aspect) == box


def test_variants_are_never_upscaled_and_large_sources_are_reduced() -> None:
    assert fitted_size(1024, 576, "16:9") == (1024, 576)
    assert fitted_size(3840, 2160, "16:9") == (1920, 1080)


def test_variants_are_webp_crops_for_each_requested_aspect() -> None:
    variants = build_variants(encoded(1536, 864), ["16:9", "1:1", "16:9"])

    assert list(variants) == ["16:9", "1:1"]
    for aspect, still in variants.items():
        with Image.open(io.BytesIO(still.data)) as image:
            assert image.format == "WEBP"
            assert image.size == (still.width, still.height)
            assert image.size == {"16:9": (1536, 864), "1:1": (864, 864)}[aspect]


async def test_variants_keep_transparency_and_can_run_in_a_thread() -> None:
    variants = await build_variants_async(encoded(400, 400, "PNG", "RGBA"), ["1:1"])

    with Image.open(io.BytesIO(variants["1:1"].data)) as image:
        assert image.mode == "RGBA"


def test_variants_carry_no_metadata() -> None:
    buffer = io.BytesIO()
    image = Image.new("RGB", (64, 64), (1, 2, 3))
    exif = image.getexif()
    exif[0x010E] = "secret description"
    image.save(buffer, format="JPEG", exif=exif)

    still = build_variants(buffer.getvalue(), ["1:1"])["1:1"]

    assert b"secret description" not in still.data


def test_screening_images_are_small_pngs() -> None:
    png = screening_png(encoded(2000, 1000, "WEBP"))

    with Image.open(io.BytesIO(png)) as image:
        assert image.format == "PNG"
        assert max(image.size) == 512
