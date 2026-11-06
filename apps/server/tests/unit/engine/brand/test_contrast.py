import pytest

from motionile.engine.brand import BrandPalette, CaptionStyle
from motionile.engine.brand.contrast import (
    BLACK,
    NEAR_BLACK,
    WHITE,
    check_brand,
    check_caption_style,
    check_palette,
    composite,
    on_color,
    parse_hex,
    ratio_between,
    to_hex,
)

PASSING = BrandPalette(
    background="#0A0A0A",
    surface="#171717",
    text="#FAFAFA",
    muted_text="#A3A3A3",
    accent="#E5E5E5",
    secondary="#8A8A8A",
)


def caption(**overrides: object) -> CaptionStyle:
    values: dict[str, object] = {
        "font": "inter",
        "text_color": "#FFFFFF",
        "background": "box",
        "background_color": "#000000",
        "background_opacity_percent": 60,
    }
    return CaptionStyle.model_validate(values | overrides)


def test_white_on_black_is_the_maximum_ratio() -> None:
    assert ratio_between(WHITE, BLACK) == pytest.approx(21.0)
    assert ratio_between(BLACK, WHITE) == pytest.approx(21.0)
    assert ratio_between(WHITE, WHITE) == pytest.approx(1.0)


def test_ratios_are_compared_unrounded() -> None:
    grey = parse_hex("#777777")
    ratio = ratio_between(grey, WHITE)
    assert 4.47 < ratio < 4.5
    report = check_caption_style(caption(text_color="#777777", background="none"))
    assert not report.passes


def test_hex_round_trips_upper_case() -> None:
    assert parse_hex("#1a2B3c") == (0x1A, 0x2B, 0x3C)
    assert to_hex((0x1A, 0x2B, 0x3C)) == "#1A2B3C"
    with pytest.raises(ValueError, match="RRGGBB"):
        parse_hex("#FFF")


def test_a_translucent_box_is_composited_over_white_and_black() -> None:
    assert composite(BLACK, WHITE, 0.6) == (102, 102, 102)
    assert composite(BLACK, BLACK, 0.6) == BLACK
    report = check_caption_style(caption())
    pairs = {check.pair: check for check in report.checks}
    assert pairs["caption_text/box_over_white"].background == "#666666"
    assert pairs["caption_text/box_over_white"].ratio == pytest.approx(5.74, abs=0.01)
    assert pairs["caption_text/box_over_black"].ratio == pytest.approx(21.0)
    assert report.passes


def test_a_light_box_that_is_too_transparent_fails_over_white() -> None:
    report = check_caption_style(caption(background_opacity_percent=20))
    assert not report.passes
    assert [check.pair for check in report.failures] == ["caption_text/box_over_white"]


def test_the_default_palette_passes_every_pair() -> None:
    report = check_palette(PASSING)
    assert report.passes
    assert {check.pair for check in report.checks} == {
        "text/background",
        "text/surface",
        "muted_text/background",
        "muted_text/surface",
        "accent/background",
        "accent/surface",
        "secondary/background",
        "on_accent/accent",
    }


def test_low_contrast_roles_are_reported_with_their_targets() -> None:
    palette = PASSING.model_copy(update={"muted_text": "#333333", "accent": "#202020"})
    failures = {check.pair: check.target for check in check_palette(palette).failures}
    assert failures["muted_text/background"] == 4.5
    assert failures["accent/background"] == 3.0


def test_text_on_an_accent_picks_white_or_near_black() -> None:
    assert on_color(parse_hex("#1E3A8A")) == WHITE
    assert on_color(parse_hex("#FDE68A")) == NEAR_BLACK


def test_brand_check_merges_palette_and_caption_reports() -> None:
    report = check_brand(PASSING, caption())
    assert len(report.checks) == len(check_palette(PASSING).checks) + 2
    assert check_brand(PASSING, None).checks == check_palette(PASSING).checks
