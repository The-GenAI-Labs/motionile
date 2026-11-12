from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from motionile.engine.brand.types import BrandPalette, CaptionStyle
from motionile.engine.render.contrast import contrast_ratio, relative_luminance

type Rgb = tuple[int, int, int]

TEXT_CONTRAST: Final = 4.5
GRAPHIC_CONTRAST: Final = 3.0
WHITE: Final[Rgb] = (255, 255, 255)
BLACK: Final[Rgb] = (0, 0, 0)
NEAR_BLACK: Final[Rgb] = (17, 17, 17)
PERCENT: Final = 100
HEX_DIGITS: Final = 6
CHANNEL_MAX: Final = 255

PALETTE_PAIRS: Final[tuple[tuple[str, str, float], ...]] = (
    ("text", "background", TEXT_CONTRAST),
    ("text", "surface", TEXT_CONTRAST),
    ("muted_text", "background", TEXT_CONTRAST),
    ("muted_text", "surface", TEXT_CONTRAST),
    ("accent", "background", GRAPHIC_CONTRAST),
    ("accent", "surface", GRAPHIC_CONTRAST),
    ("secondary", "background", GRAPHIC_CONTRAST),
)


def parse_hex(color: str) -> Rgb:
    digits = color.removeprefix("#")
    if len(digits) != HEX_DIGITS:
        raise ValueError("a colour is written as #RRGGBB")
    value = int(digits, 16)
    return (value >> 16) & CHANNEL_MAX, (value >> 8) & CHANNEL_MAX, value & CHANNEL_MAX


def to_hex(rgb: Rgb) -> str:
    red, green, blue = rgb
    return f"#{red:02X}{green:02X}{blue:02X}"


def luminance_of(rgb: Rgb) -> float:
    return relative_luminance(*rgb)


def ratio_between(first: Rgb, second: Rgb) -> float:
    return contrast_ratio(luminance_of(first), luminance_of(second))


def composite(top: Rgb, bottom: Rgb, opacity: float) -> Rgb:
    weight = min(max(opacity, 0.0), 1.0)
    red, green, blue = (round(upper * weight + lower * (1 - weight)) for upper, lower in zip(top, bottom, strict=True))
    return red, green, blue


def on_color(background: Rgb) -> Rgb:
    return WHITE if ratio_between(WHITE, background) >= ratio_between(NEAR_BLACK, background) else NEAR_BLACK


@dataclass(frozen=True, slots=True)
class ContrastCheck:
    pair: str
    foreground: str
    background: str
    ratio: float
    target: float
    adjusted: bool = False

    @property
    def passes(self) -> bool:
        return self.ratio >= self.target


@dataclass(frozen=True, slots=True)
class ContrastReport:
    checks: tuple[ContrastCheck, ...]

    @property
    def passes(self) -> bool:
        return all(check.passes for check in self.checks)

    @property
    def failures(self) -> tuple[ContrastCheck, ...]:
        return tuple(check for check in self.checks if not check.passes)

    def merged(self, other: "ContrastReport") -> "ContrastReport":
        return ContrastReport(self.checks + other.checks)


def measured(pair: str, foreground: Rgb, background: Rgb, target: float, *, adjusted: bool = False) -> ContrastCheck:
    return ContrastCheck(
        pair=pair,
        foreground=to_hex(foreground),
        background=to_hex(background),
        ratio=ratio_between(foreground, background),
        target=target,
        adjusted=adjusted,
    )


def palette_roles(palette: BrandPalette) -> dict[str, Rgb]:
    return {
        "background": parse_hex(palette.background),
        "surface": parse_hex(palette.surface),
        "text": parse_hex(palette.text),
        "muted_text": parse_hex(palette.muted_text),
        "accent": parse_hex(palette.accent),
        "secondary": parse_hex(palette.secondary),
    }


def check_palette(palette: BrandPalette, adjusted: Sequence[str] = ()) -> ContrastReport:
    roles = palette_roles(palette)
    checks = [
        measured(
            f"{foreground}/{background}", roles[foreground], roles[background], target, adjusted=foreground in adjusted
        )
        for foreground, background, target in PALETTE_PAIRS
    ]
    accent = roles["accent"]
    checks.append(measured("on_accent/accent", on_color(accent), accent, TEXT_CONTRAST, adjusted="accent" in adjusted))
    return ContrastReport(tuple(checks))


def caption_surfaces(style: CaptionStyle) -> tuple[tuple[str, Rgb], ...]:
    if style.background == "none":
        return (("caption_text/white_frame", WHITE), ("caption_text/black_frame", BLACK))
    fill = parse_hex(style.background_color)
    opacity = style.background_opacity_percent / PERCENT
    return (
        (f"caption_text/{style.background}_over_white", composite(fill, WHITE, opacity)),
        (f"caption_text/{style.background}_over_black", composite(fill, BLACK, opacity)),
    )


def check_caption_style(style: CaptionStyle) -> ContrastReport:
    text = parse_hex(style.text_color)
    return ContrastReport(
        tuple(measured(pair, text, surface, TEXT_CONTRAST) for pair, surface in caption_surfaces(style))
    )


def check_brand(palette: BrandPalette, caption_style: CaptionStyle | None) -> ContrastReport:
    report = check_palette(palette)
    return report if caption_style is None else report.merged(check_caption_style(caption_style))
