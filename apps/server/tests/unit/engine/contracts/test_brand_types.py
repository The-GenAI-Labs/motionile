import unicodedata
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from motionile.engine.brand import (
    MAX_BANNED_WORDS,
    MAX_DEFAULT_HASHTAGS,
    TONE_PRESETS,
    BrandCopyRules,
    BrandPalette,
    BrandTokens,
    CaptionStyle,
    EndCard,
    IntroSpec,
    LogoRef,
    Pronunciation,
    Watermark,
)

ZERO_WIDTH_JOINER = chr(0x200D)
RIGHT_TO_LEFT_OVERRIDE = chr(0x202E)
LOGO = UUID("0199eb00-0000-7000-8000-0000000000c1")
PALETTE = {
    "background": "#0B0B0F",
    "surface": "#16161D",
    "text": "#F5F5F7",
    "mutedText": "#A1A1AA",
    "accent": "#7C5CFF",
    "secondary": "#22D3EE",
}
CAPTION = {"font": "inter", "textColor": "#FFFFFF", "backgroundColor": "#000000"}


def tokens(**overrides: object) -> dict[str, Any]:
    return {
        "palette": PALETTE,
        "headingFamily": "Space Grotesk",
        "bodyFamily": "Noto Serif Devanagari",
        "captionStyle": CAPTION,
        **overrides,
    }


def test_a_palette_normalizes_colors_to_upper_case() -> None:
    palette = BrandPalette.model_validate({**PALETTE, "accent": "#7c5cff"})

    assert palette.accent == "#7C5CFF"


@pytest.mark.parametrize("color", ["7C5CFF", "#7C5CF", "#7C5CFFAA", "red", "#GGGGGG", "url(#x)"])
def test_a_palette_rejects_anything_but_six_digit_hex(color: str) -> None:
    with pytest.raises(ValidationError):
        BrandPalette.model_validate({**PALETTE, "text": color})


def test_empty_feature_documents_are_disabled_by_default() -> None:
    assert not IntroSpec.model_validate({}).enabled
    assert not Watermark.model_validate({}).enabled
    assert not EndCard.model_validate({}).enabled


@pytest.mark.parametrize(
    ("model", "values"),
    [
        (IntroSpec, {"durationMs": 999}),
        (IntroSpec, {"durationMs": 3001}),
        (IntroSpec, {"motion": "spin"}),
        (Watermark, {"opacityPercent": 5}),
        (Watermark, {"scalePercent": 25}),
        (Watermark, {"position": "center"}),
        (EndCard, {"durationMs": 1500}),
        (EndCard, {"enabled": True}),
        (EndCard, {"url": "http://motionile.com"}),
        (EndCard, {"url": "https://motionile.com/" + "a" * 200}),
        (EndCard, {"handle": "@with space"}),
        (EndCard, {"ctaText": "x" * 61}),
        (CaptionStyle, {**CAPTION, "sizePercent": 150}),
        (CaptionStyle, {**CAPTION, "backgroundOpacityPercent": 101}),
        (CaptionStyle, {**CAPTION, "font": "Inter Bold"}),
    ],
)
def test_out_of_range_brand_settings_are_rejected(model: type[Any], values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(values)


def test_an_enabled_end_card_carries_its_call_to_action() -> None:
    card = EndCard.model_validate({"enabled": True, "ctaText": "Start free", "url": "https://motionile.com/start"})

    assert card.show_credits
    assert card.duration_ms == 3000


def test_tokens_need_a_logo_for_the_watermark_and_the_intro() -> None:
    with pytest.raises(ValidationError, match="needs a logo"):
        BrandTokens.model_validate(tokens(watermark={"enabled": True}))
    with pytest.raises(ValidationError, match="needs a logo"):
        BrandTokens.model_validate(tokens(intro={"enabled": True}))

    logo = {"assetId": str(LOGO), "width": 512, "height": 256, "variants": {"on-dark": str(LOGO)}}
    branded = BrandTokens.model_validate(tokens(logo=logo, watermark={"enabled": True}, intro={"enabled": True}))

    assert branded.version == 1
    assert isinstance(branded.logo, LogoRef)


@pytest.mark.parametrize("family", ["Inter;}body{", "Inter'", "", "x" * 81, "-apple-system"])
def test_font_families_are_safe_to_place_in_css(family: str) -> None:
    with pytest.raises(ValidationError):
        BrandTokens.model_validate(tokens(headingFamily=family))


def test_pronunciations_are_normalized_to_nfc_and_say_how_to_speak() -> None:
    decomposed = unicodedata.normalize("NFD", "Café")

    entry = Pronunciation.model_validate({"term": decomposed, "spokenAs": "ka-fay"})

    assert entry.term == "Café"
    assert entry.case_sensitive
    assert entry.whole_word
    with pytest.raises(ValidationError, match="spoken form or an IPA"):
        Pronunciation.model_validate({"term": "Motionile"})


def test_devanagari_joiners_are_allowed_but_bidirectional_overrides_are_not() -> None:
    assert Pronunciation.model_validate({"term": "क्" + ZERO_WIDTH_JOINER + "ष", "ipa": "kʂ"}).ipa == "kʂ"
    with pytest.raises(ValidationError, match="control, private or bidirectional"):
        Pronunciation.model_validate({"term": "evil" + RIGHT_TO_LEFT_OVERRIDE + "txt", "spokenAs": "x"})


def test_copy_rules_bound_hashtags_and_banned_words() -> None:
    rules = BrandCopyRules.model_validate(
        {"tonePreset": "friendly", "language": "hi-IN", "defaultHashtags": ["मोशनाइल", "explainers"]}
    )

    assert rules.default_hashtags == ["मोशनाइल", "explainers"]
    with pytest.raises(ValidationError):
        BrandCopyRules.model_validate(
            {"tonePreset": "calm", "language": "en", "defaultHashtags": ["x"] * (MAX_DEFAULT_HASHTAGS + 1)}
        )
    with pytest.raises(ValidationError):
        BrandCopyRules.model_validate(
            {"tonePreset": "calm", "language": "en", "bannedWords": ["x"] * (MAX_BANNED_WORDS + 1)}
        )
    with pytest.raises(ValidationError):
        BrandCopyRules.model_validate({"tonePreset": "calm", "language": "en", "defaultHashtags": ["#tag"]})


def test_a_custom_tone_needs_notes() -> None:
    assert "custom" in TONE_PRESETS
    with pytest.raises(ValidationError, match="tone notes"):
        BrandCopyRules.model_validate({"tonePreset": "custom", "language": "en"})
    assert BrandCopyRules.model_validate({"tonePreset": "custom", "toneNotes": "Dry wit", "language": "en"})
