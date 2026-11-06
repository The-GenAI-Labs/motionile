import itertools

import pytest

from motionile.engine.brand.oklch import (
    Oklch,
    gamut_map,
    hue_distance,
    in_gamut,
    oklch_to_rgb,
    rgb_to_oklab,
    rgb_to_oklch,
)


def test_pure_red_matches_the_css_color_4_reference() -> None:
    red = rgb_to_oklch((255, 0, 0))
    assert red.lightness == pytest.approx(0.62796, abs=1e-4)
    assert red.chroma == pytest.approx(0.25768, abs=1e-4)
    assert red.hue == pytest.approx(29.2339, abs=1e-3)


def test_white_and_black_sit_at_the_ends_of_lightness() -> None:
    white = rgb_to_oklab((255, 255, 255))
    black = rgb_to_oklab((0, 0, 0))
    assert white.lightness == pytest.approx(1.0, abs=1e-6)
    assert abs(white.a) < 1e-6
    assert abs(white.b) < 1e-6
    assert black.lightness == pytest.approx(0.0, abs=1e-9)


def test_every_sampled_srgb_colour_round_trips_exactly() -> None:
    for red, green, blue in itertools.product(range(0, 256, 17), repeat=3):
        assert oklch_to_rgb(rgb_to_oklch((red, green, blue))) == (red, green, blue)


def test_out_of_gamut_colours_are_mapped_by_reducing_chroma() -> None:
    vivid = Oklch(0.7, 0.4, 145.0)
    mapped = gamut_map(vivid)
    assert in_gamut(mapped)
    assert rgb_to_oklch(oklch_to_rgb(vivid)).chroma < vivid.chroma
    assert hue_distance(rgb_to_oklch(oklch_to_rgb(vivid)).hue, vivid.hue) < 6


def test_lightness_extremes_map_to_white_and_black() -> None:
    assert oklch_to_rgb(Oklch(1.2, 0.1, 30)) == (255, 255, 255)
    assert oklch_to_rgb(Oklch(-0.1, 0.1, 30)) == (0, 0, 0)


@pytest.mark.parametrize(("first", "second", "expected"), [(10, 350, 20), (0, 180, 180), (90, 45, 45), (5, 5, 0)])
def test_hue_distance_wraps_around_the_circle(first: float, second: float, expected: float) -> None:
    assert hue_distance(first, second) == pytest.approx(expected)
