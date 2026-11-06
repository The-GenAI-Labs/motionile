import io

import pytest
from PIL import Image, ImageDraw

from motionile.engine.brand.contrast import BLACK, WHITE, luminance_of, parse_hex, ratio_between
from motionile.engine.brand.oklch import hue_distance, rgb_to_oklch
from motionile.engine.brand.palette import (
    PaletteSourceError,
    enforce_contrast,
    extract_swatches,
    suggest_palette,
    suggest_palette_from_image,
)


def two_colour_logo() -> Image.Image:
    image = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 119, 99), fill=(230, 60, 40, 255))
    draw.rectangle((120, 0, 199, 99), fill=(30, 90, 200, 255))
    return image


def png_bytes(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def test_swatches_ignore_transparent_pixels_and_rank_by_count() -> None:
    swatches = extract_swatches(two_colour_logo())
    assert [swatch.rgb for swatch in swatches][:2] == [(230, 60, 40), (30, 90, 200)]
    assert swatches[0].count > swatches[1].count


def test_a_suggestion_is_compliant_and_keeps_the_logo_hues() -> None:
    suggestion = suggest_palette_from_image(two_colour_logo())
    assert suggestion.report.passes
    assert suggestion.warnings == ()
    accent = rgb_to_oklch(parse_hex(suggestion.palette.accent))
    secondary = rgb_to_oklch(parse_hex(suggestion.palette.secondary))
    assert hue_distance(accent.hue, rgb_to_oklch((230, 60, 40)).hue) < 5
    assert hue_distance(secondary.hue, rgb_to_oklch((30, 90, 200)).hue) < 5
    assert luminance_of(parse_hex(suggestion.palette.background)) < 0.05


def test_suggestions_are_deterministic() -> None:
    first = suggest_palette(png_bytes(two_colour_logo()))
    second = suggest_palette(png_bytes(two_colour_logo()))
    assert first.palette == second.palette
    assert first.swatches == second.swatches


def test_a_dominant_light_neutral_becomes_a_light_background() -> None:
    image = Image.new("RGB", (64, 64), (250, 250, 250))
    ImageDraw.Draw(image).rectangle((10, 10, 30, 30), fill=(255, 200, 0))
    suggestion = suggest_palette_from_image(image)
    assert suggestion.palette.background == "#FAFAFA"
    assert luminance_of(parse_hex(suggestion.palette.text)) < 0.05
    assert suggestion.report.passes


def test_a_monochrome_logo_warns_and_still_passes() -> None:
    image = Image.new("RGB", (32, 32), (20, 20, 20))
    ImageDraw.Draw(image).rectangle((8, 8, 24, 24), fill=(200, 200, 200))
    suggestion = suggest_palette_from_image(image)
    assert "no_chromatic_colors" in suggestion.warnings
    assert suggestion.report.passes


def test_a_fully_transparent_logo_has_no_palette() -> None:
    with pytest.raises(PaletteSourceError) as raised:
        suggest_palette_from_image(Image.new("RGBA", (16, 16), (255, 0, 0, 0)))
    assert raised.value.reason == "palette_source_transparent"


def test_enforcement_moves_lightness_until_the_unrounded_target_is_met() -> None:
    background = (10, 10, 10)
    adjusted = enforce_contrast((80, 30, 30), [background], 4.5)
    assert adjusted.adjusted
    assert not adjusted.fallback
    assert ratio_between(adjusted.rgb, background) >= 4.5
    assert hue_distance(rgb_to_oklch(adjusted.rgb).hue, rgb_to_oklch((80, 30, 30)).hue) < 10


def test_a_colour_that_already_passes_is_unchanged() -> None:
    result = enforce_contrast(WHITE, [BLACK], 4.5)
    assert result.rgb == WHITE
    assert not result.adjusted


def test_an_impossible_target_falls_back_to_white_or_black() -> None:
    result = enforce_contrast((128, 128, 128), [WHITE, BLACK], 15.0)
    assert result.fallback
    assert result.rgb in {WHITE, BLACK}
