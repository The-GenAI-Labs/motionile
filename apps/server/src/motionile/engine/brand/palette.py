import io
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from PIL import Image

from motionile.engine.brand.contrast import (
    BLACK,
    GRAPHIC_CONTRAST,
    NEAR_BLACK,
    TEXT_CONTRAST,
    WHITE,
    ContrastReport,
    Rgb,
    check_palette,
    luminance_of,
    ratio_between,
    to_hex,
)
from motionile.engine.brand.oklch import Oklch, hue_distance, oklch_to_rgb, rgb_to_oklch
from motionile.engine.brand.types import BrandPalette

SWATCH_COUNT: Final = 8
THUMBNAIL_SIDE: Final = 128
OPAQUE_ALPHA: Final = 128
KMEANS_PASSES: Final = 2
NEUTRAL_CHROMA: Final = 0.03
SECONDARY_HUE_DISTANCE: Final = 30.0
DERIVED_SECONDARY_HUE_SHIFT: Final = 40.0
DERIVED_SECONDARY_LIGHTNESS_SHIFT: Final = 0.12
DOMINANT_BACKGROUND_SHARE: Final = 0.4
DARK_LUMINANCE: Final = 0.18
BACKGROUND_LIGHTNESS: Final = 0.18
SURFACE_STEP_ON_DARK: Final = 0.06
SURFACE_STEP_ON_LIGHT: Final = -0.05
BACKGROUND_MAX_CHROMA: Final = 0.02
TEXT_ON_DARK: Final = 0.97
TEXT_ON_LIGHT: Final = 0.2
MUTED_ON_DARK: Final = 0.78
MUTED_ON_LIGHT: Final = 0.42
TEXT_MAX_CHROMA: Final = 0.01
SEARCH_STEPS: Final = 24
FULL_TURN: Final = 360.0
CHANNELS_RGBA: Final = 4

type ContrastGoal = Callable[[Rgb], bool]


class PaletteSourceError(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Swatch:
    rgb: Rgb
    count: int
    color: Oklch

    @property
    def hex(self) -> str:
        return to_hex(self.rgb)

    @property
    def is_neutral(self) -> bool:
        return self.color.chroma < NEUTRAL_CHROMA

    @property
    def weight(self) -> float:
        return self.count * self.color.chroma


@dataclass(frozen=True, slots=True)
class AdjustedColor:
    rgb: Rgb
    adjusted: bool
    fallback: bool


@dataclass(frozen=True, slots=True)
class PaletteSuggestion:
    palette: BrandPalette
    report: ContrastReport
    swatches: tuple[Swatch, ...]
    warnings: tuple[str, ...]


def meets_all(requirements: Sequence[tuple[Rgb, float]]) -> ContrastGoal:
    def goal(color: Rgb) -> bool:
        return all(ratio_between(color, background) >= target for background, target in requirements)

    return goal


def readable_on(color: Rgb) -> bool:
    return max(ratio_between(WHITE, color), ratio_between(NEAR_BLACK, color)) >= TEXT_CONTRAST


def both(first: ContrastGoal, second: ContrastGoal) -> ContrastGoal:
    def goal(color: Rgb) -> bool:
        return first(color) and second(color)

    return goal


def search_lightness(color: Oklch, end: float, goal: ContrastGoal) -> Rgb | None:
    if not goal(oklch_to_rgb(color.with_lightness(end))):
        return None
    failing, passing = color.lightness, end
    for _ in range(SEARCH_STEPS):
        middle = (failing + passing) / 2
        if goal(oklch_to_rgb(color.with_lightness(middle))):
            passing = middle
        else:
            failing = middle
    return oklch_to_rgb(color.with_lightness(passing))


def enforce(color: Rgb, goal: ContrastGoal, *, lighten_first: bool) -> AdjustedColor:
    if goal(color):
        return AdjustedColor(color, adjusted=False, fallback=False)
    start = rgb_to_oklch(color)
    for end in (1.0, 0.0) if lighten_first else (0.0, 1.0):
        found = search_lightness(start, end, goal)
        if found is not None:
            return AdjustedColor(found, adjusted=True, fallback=False)
    preferred = (WHITE, BLACK) if lighten_first else (BLACK, WHITE)
    passing = [candidate for candidate in preferred if goal(candidate)]
    return AdjustedColor(passing[0] if passing else preferred[0], adjusted=True, fallback=True)


def enforce_contrast(color: Rgb, backgrounds: Sequence[Rgb], target: float) -> AdjustedColor:
    dark = all(luminance_of(background) < DARK_LUMINANCE for background in backgrounds)
    return enforce(color, meets_all([(background, target) for background in backgrounds]), lighten_first=dark)


def opaque_pixels(image: Image.Image) -> bytes:
    rgba = image.convert("RGBA").tobytes()
    kept = bytearray()
    for offset in range(0, len(rgba), CHANNELS_RGBA):
        if rgba[offset + 3] >= OPAQUE_ALPHA:
            kept.extend(rgba[offset : offset + 3])
    return bytes(kept)


def swatch_order(swatch: Swatch) -> tuple[int, int, int, int]:
    red, green, blue = swatch.rgb
    return -swatch.count, red, green, blue


def extract_swatches(image: Image.Image, *, colors: int = SWATCH_COUNT) -> tuple[Swatch, ...]:
    small = image.copy()
    small.thumbnail((THUMBNAIL_SIDE, THUMBNAIL_SIDE))
    pixels = opaque_pixels(small)
    if not pixels:
        raise PaletteSourceError("palette_source_transparent")
    strip = Image.frombytes("RGB", (len(pixels) // 3, 1), pixels)
    quantized = strip.quantize(
        colors=colors, method=Image.Quantize.MEDIANCUT, kmeans=KMEANS_PASSES, dither=Image.Dither.NONE
    )
    palette = quantized.getpalette() or []
    counts = quantized.getcolors(maxcolors=256) or []
    merged: dict[Rgb, int] = {}
    for count, index in counts:
        if not isinstance(index, int):
            continue
        base = index * 3
        rgb = (palette[base], palette[base + 1], palette[base + 2])
        merged[rgb] = merged.get(rgb, 0) + int(count)
    swatches = [Swatch(rgb, count, rgb_to_oklch(rgb)) for rgb, count in merged.items()]
    return tuple(sorted(swatches, key=swatch_order))


def chromatic_order(swatch: Swatch) -> tuple[float, int, int, int, int]:
    red, green, blue = swatch.rgb
    return -swatch.weight, -swatch.count, red, green, blue


def neutral_from(color: Oklch, lightness: float) -> Rgb:
    return oklch_to_rgb(Oklch(lightness, min(color.chroma, BACKGROUND_MAX_CHROMA), color.hue))


def pick_background(swatches: Sequence[Swatch], accent: Swatch | None) -> Rgb:
    total = sum(swatch.count for swatch in swatches)
    dominant = swatches[0]
    if dominant.is_neutral and total > 0 and dominant.count / total >= DOMINANT_BACKGROUND_SHARE:
        return dominant.rgb
    tint = accent.color if accent is not None else Oklch(BACKGROUND_LIGHTNESS, 0.0, 0.0)
    return neutral_from(tint, BACKGROUND_LIGHTNESS)


def pick_secondary(chromatic: Sequence[Swatch], accent: Oklch, dark: bool) -> Rgb:
    for swatch in chromatic[1:]:
        if hue_distance(swatch.color.hue, accent.hue) >= SECONDARY_HUE_DISTANCE:
            return swatch.rgb
    shift = DERIVED_SECONDARY_LIGHTNESS_SHIFT if dark else -DERIVED_SECONDARY_LIGHTNESS_SHIFT
    lightness = min(max(accent.lightness + shift, 0.0), 1.0)
    return oklch_to_rgb(Oklch(lightness, accent.chroma, (accent.hue + DERIVED_SECONDARY_HUE_SHIFT) % FULL_TURN))


def neutral_accent(swatches: Sequence[Swatch], background: Rgb) -> Rgb:
    candidates = [swatch.rgb for swatch in swatches if swatch.rgb != background]
    if not candidates:
        return WHITE if luminance_of(background) < DARK_LUMINANCE else BLACK
    return max(candidates, key=lambda rgb: (ratio_between(rgb, background), rgb))


def suggest_from_swatches(swatches: Sequence[Swatch]) -> PaletteSuggestion:
    if not swatches:
        raise PaletteSourceError("palette_source_transparent")
    warnings: list[str] = []
    chromatic = sorted((swatch for swatch in swatches if not swatch.is_neutral), key=chromatic_order)
    accent_swatch = chromatic[0] if chromatic else None
    if accent_swatch is None:
        warnings.append("no_chromatic_colors")
    background = pick_background(swatches, accent_swatch)
    dark = luminance_of(background) < DARK_LUMINANCE
    background_color = rgb_to_oklch(background)
    surface_lightness = background_color.lightness + (SURFACE_STEP_ON_DARK if dark else SURFACE_STEP_ON_LIGHT)
    surface = neutral_from(background_color, min(max(surface_lightness, 0.0), 1.0))
    grounds = [(background, TEXT_CONTRAST), (surface, TEXT_CONTRAST)]
    tint = background_color.hue
    text = enforce(
        oklch_to_rgb(Oklch(TEXT_ON_DARK if dark else TEXT_ON_LIGHT, TEXT_MAX_CHROMA, tint)),
        meets_all(grounds),
        lighten_first=dark,
    )
    muted = enforce(
        oklch_to_rgb(Oklch(MUTED_ON_DARK if dark else MUTED_ON_LIGHT, TEXT_MAX_CHROMA, tint)),
        meets_all(grounds),
        lighten_first=dark,
    )
    accent_source = accent_swatch.rgb if accent_swatch is not None else neutral_accent(swatches, background)
    accent = enforce(
        accent_source,
        both(meets_all([(background, GRAPHIC_CONTRAST), (surface, GRAPHIC_CONTRAST)]), readable_on),
        lighten_first=dark,
    )
    secondary = enforce(
        pick_secondary(chromatic, rgb_to_oklch(accent.rgb), dark),
        meets_all([(background, GRAPHIC_CONTRAST)]),
        lighten_first=dark,
    )
    adjusted: list[str] = []
    for role, result in (("text", text), ("muted_text", muted), ("accent", accent), ("secondary", secondary)):
        if result.adjusted:
            adjusted.append(role)
        if result.fallback:
            warnings.append(f"{role}_fallback")
    palette = BrandPalette(
        background=to_hex(background),
        surface=to_hex(surface),
        text=to_hex(text.rgb),
        muted_text=to_hex(muted.rgb),
        accent=to_hex(accent.rgb),
        secondary=to_hex(secondary.rgb),
    )
    return PaletteSuggestion(palette, check_palette(palette, adjusted), tuple(swatches), tuple(warnings))


def suggest_palette_from_image(image: Image.Image) -> PaletteSuggestion:
    return suggest_from_swatches(extract_swatches(image))


def suggest_palette(png: bytes) -> PaletteSuggestion:
    with Image.open(io.BytesIO(png), formats=("PNG",)) as image:
        image.load()
        return suggest_palette_from_image(image)
