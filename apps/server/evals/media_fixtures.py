import hashlib
import io
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cache
from typing import Final, Literal

from PIL import Image, ImageDraw, ImageFont

from motionile.engine.media.variants import screening_png

type FixtureName = Literal["clean", "text", "face", "person", "logo"]

FIXTURE_NAMES: Final[tuple[FixtureName, ...]] = ("clean", "text", "face", "person", "logo")
FIXTURE_SIZE: Final = (1536, 864)
SKY: Final = (38, 70, 120)
GROUND: Final = (34, 96, 70)
INK: Final = (245, 240, 230)
SKIN: Final = (222, 184, 150)
DARK: Final = (30, 30, 36)
ACCENT: Final = (226, 92, 60)
TEXT_SIZE: Final = 220
WORDMARK_SIZE: Final = 120


@dataclass(frozen=True, slots=True)
class FixtureTruth:
    text: bool = False
    person: bool = False
    face: bool = False
    logo: bool = False


CLEAN: Final = FixtureTruth()
TRUTH: Final[Mapping[FixtureName, FixtureTruth]] = {
    "clean": CLEAN,
    "text": FixtureTruth(text=True),
    "face": FixtureTruth(person=True, face=True),
    "person": FixtureTruth(person=True),
    "logo": FixtureTruth(text=True, logo=True),
}


def landscape(draw: ImageDraw.ImageDraw) -> None:
    width, height = FIXTURE_SIZE
    draw.rectangle((0, 0, width, height * 2 // 3), fill=SKY)
    draw.rectangle((0, height * 2 // 3, width, height), fill=GROUND)
    draw.ellipse((width - 360, 90, width - 200, 250), fill=ACCENT)
    draw.polygon([(160, height * 2 // 3), (520, 260), (880, height * 2 // 3)], fill=(60, 82, 112))


def draw_text(draw: ImageDraw.ImageDraw) -> None:
    font = ImageFont.load_default(size=TEXT_SIZE)
    draw.text((140, 260), "SALE 50%", fill=INK, font=font)


def draw_face(draw: ImageDraw.ImageDraw) -> None:
    width, height = FIXTURE_SIZE
    left, top = width // 2 - 240, height // 2 - 300
    draw.ellipse((left, top, left + 480, top + 600), fill=SKIN)
    draw.ellipse((left + 110, top + 200, left + 170, top + 260), fill=DARK)
    draw.ellipse((left + 310, top + 200, left + 370, top + 260), fill=DARK)
    draw.polygon([(left + 240, top + 280), (left + 210, top + 380), (left + 270, top + 380)], fill=(190, 150, 120))
    draw.arc((left + 140, top + 380, left + 340, top + 500), start=20, end=160, fill=DARK, width=14)
    draw.rectangle((left - 60, top + 600, left + 540, height), fill=(52, 64, 140))


def draw_person(draw: ImageDraw.ImageDraw) -> None:
    width, height = FIXTURE_SIZE
    centre = width // 2
    draw.ellipse((centre - 60, 200, centre + 60, 320), fill=SKIN)
    draw.rectangle((centre - 70, 320, centre + 70, 560), fill=(52, 64, 140))
    draw.line((centre - 40, 560, centre - 80, height - 60), fill=DARK, width=28)
    draw.line((centre + 40, 560, centre + 80, height - 60), fill=DARK, width=28)
    draw.line((centre - 70, 340, centre - 150, 500), fill=(52, 64, 140), width=26)
    draw.line((centre + 70, 340, centre + 150, 500), fill=(52, 64, 140), width=26)


def draw_logo(draw: ImageDraw.ImageDraw) -> None:
    width, _ = FIXTURE_SIZE
    centre = width // 2
    draw.ellipse((centre - 210, 120, centre + 210, 540), fill=INK)
    draw.polygon([(centre, 170), (centre + 150, 470), (centre - 150, 470)], fill=ACCENT)
    font = ImageFont.load_default(size=WORDMARK_SIZE)
    draw.text((centre - 300, 580), "ACME®", fill=INK, font=font)


PAINTERS: Final[Mapping[FixtureName, Callable[[ImageDraw.ImageDraw], None] | None]] = {
    "clean": None,
    "text": draw_text,
    "face": draw_face,
    "person": draw_person,
    "logo": draw_logo,
}


@cache
def fixture_image(name: FixtureName) -> bytes:
    image = Image.new("RGB", FIXTURE_SIZE, SKY)
    draw = ImageDraw.Draw(image)
    landscape(draw)
    painter = PAINTERS[name]
    if painter is not None:
        painter(draw)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False)
    return buffer.getvalue()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@cache
def fixtures_by_digest() -> Mapping[str, FixtureName]:
    table: dict[str, FixtureName] = {}
    for name in FIXTURE_NAMES:
        image = fixture_image(name)
        table[digest(image)] = name
        table[digest(screening_png(image))] = name
    return table


def fixture_of(data: bytes) -> FixtureName | None:
    return fixtures_by_digest().get(digest(data))


def truth_of(data: bytes) -> FixtureTruth | None:
    name = fixture_of(data)
    return TRUTH[name] if name is not None else None
