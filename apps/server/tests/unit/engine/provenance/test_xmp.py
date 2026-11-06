import io

import pytest
from PIL import Image
from tests.fakes.provenance import tiny_image

from motionile.engine.provenance.manifest import DigitalSourceType
from motionile.engine.provenance.xmp import ImageFormat, XmpError, write_digital_source_type, xmp_packet

GENERATED = DigitalSourceType.TRAINED_ALGORITHMIC_MEDIA
COMPOSITE = DigitalSourceType.COMPOSITE_SYNTHETIC


def decoded(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def xmp_of(image: Image.Image) -> bytes:
    raw = image.info.get("xmp") or image.info.get("XML:com.adobe.xmp")
    assert raw is not None
    return raw.encode() if isinstance(raw, str) else bytes(raw)


@pytest.mark.parametrize(
    ("image_format", "fmt", "options"),
    [
        ("PNG", ImageFormat.PNG, {}),
        ("JPEG", ImageFormat.JPEG, {"quality": 90}),
        ("WEBP", ImageFormat.WEBP, {"quality": 80}),
        ("WEBP", ImageFormat.WEBP, {"lossless": True}),
    ],
)
def test_the_source_type_is_written_without_changing_the_pixels(
    image_format: str, fmt: ImageFormat, options: dict[str, object]
) -> None:
    original = tiny_image(image_format, options=options)

    tagged = write_digital_source_type(original, fmt, GENERATED, "gpt-image")

    image = decoded(tagged)
    assert image.size == (32, 18)
    assert decoded(original).tobytes() == image.tobytes()
    packet = xmp_of(image)
    assert GENERATED.value.encode() in packet
    assert b'Iptc4xmpExt:AISystemUsed="gpt-image"' in packet


def test_a_lossless_webp_with_alpha_keeps_its_alpha() -> None:
    original = tiny_image("WEBP", mode="RGBA", options={"lossless": True})

    image = decoded(write_digital_source_type(original, ImageFormat.WEBP, COMPOSITE))

    assert image.mode == "RGBA"
    assert decoded(original).tobytes() == image.tobytes()


def test_an_extended_webp_gets_its_flag_set_and_its_chunks_kept() -> None:
    original = tiny_image("WEBP", options={"quality": 80, "exif": b"Exif\x00\x00MM\x00*\x00\x00\x00\x08\x00\x00"})

    image = decoded(write_digital_source_type(original, ImageFormat.WEBP, COMPOSITE))

    assert COMPOSITE.value.encode() in xmp_of(image)
    assert "exif" in image.info


@pytest.mark.parametrize(
    ("image_format", "fmt"), [("PNG", ImageFormat.PNG), ("JPEG", ImageFormat.JPEG), ("WEBP", ImageFormat.WEBP)]
)
def test_writing_again_replaces_the_previous_packet(image_format: str, fmt: ImageFormat) -> None:
    once = write_digital_source_type(tiny_image(image_format), fmt, GENERATED)

    twice = write_digital_source_type(once, fmt, COMPOSITE)

    assert twice.count(b"x:xmpmeta") == 2
    assert GENERATED.value.encode() not in twice
    assert COMPOSITE.value.encode() in twice


@pytest.mark.parametrize(
    ("data", "fmt"),
    [
        (b"not an image", ImageFormat.PNG),
        (b"not an image", ImageFormat.JPEG),
        (b"not an image", ImageFormat.WEBP),
    ],
)
def test_other_bytes_are_refused(data: bytes, fmt: ImageFormat) -> None:
    with pytest.raises(XmpError):
        write_digital_source_type(data, fmt, GENERATED)


def test_a_truncated_png_is_refused() -> None:
    data = tiny_image("PNG")

    with pytest.raises(XmpError, match="truncated"):
        write_digital_source_type(data[:40], ImageFormat.PNG, GENERATED)


def test_the_ai_system_name_cannot_break_the_packet() -> None:
    with pytest.raises(XmpError):
        xmp_packet(GENERATED, 'Motionile" onload="x')


def test_the_packet_names_the_iptc_extension_namespace() -> None:
    packet = xmp_packet(COMPOSITE, "Motionile")

    assert b'xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/"' in packet
    assert b"Iptc4xmpExt:DigitalSourceType" in packet
