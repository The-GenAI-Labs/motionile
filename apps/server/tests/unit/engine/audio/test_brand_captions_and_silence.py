import pytest

from motionile.engine.audio.models import WordTiming
from motionile.engine.audio.narration import NarrationError, assemble_narration, silence_wav, silent_scene
from motionile.engine.audio.subtitles import (
    CAPTION_LAYOUTS,
    AssCaptionStyle,
    CaptionStyleError,
    CueSettings,
    ass_colour,
    build_cues,
    cue_settings_for,
    render_ass,
)
from motionile.engine.audio.wav import parse_wav

WORDS = [WordTiming("Brand", 0, 300), WordTiming("captions", 300, 700), WordTiming("work.", 700, 1000)]


def style_line(document: str, name: str) -> list[str]:
    line = next(item for item in document.splitlines() if item.startswith(f"Style: {name},"))
    return line.removeprefix("Style: ").split(",")


def test_the_default_document_is_unchanged_without_a_style() -> None:
    cues = build_cues(WORDS)

    assert render_ass(cues, "16:9") == render_ass(cues, "16:9", style=None)
    assert style_line(render_ass(cues, "16:9"), "Default")[1:8] == [
        "Geist",
        "48",
        "&H00FFFFFF",
        "&H00FFFFFF",
        "&H66000000",
        "&H66000000",
        "0",
    ]


@pytest.mark.parametrize(
    ("colour", "opacity", "expected"),
    [
        ("#FFFFFF", 100, "&H00FFFFFF"),
        ("#112233", 100, "&H00332211"),
        ("#000000", 60, "&H66000000"),
        ("#ff0000", 0, "&HFF0000FF"),
    ],
)
def test_colours_are_alpha_blue_green_red(colour: str, opacity: int, expected: str) -> None:
    assert ass_colour(colour, opacity) == expected


def test_a_box_style_maps_font_colours_and_position() -> None:
    style = AssCaptionStyle(
        latin_font="Poppins",
        devanagari_font="Poppins",
        size_percent=120,
        text_colour="#FFEE00",
        background="box",
        background_colour="#101820",
        background_opacity_percent=80,
        position="top",
    )

    fields = style_line(render_ass(build_cues(WORDS), "9:16", style=style), "Default")

    assert fields[1] == "Poppins"
    assert fields[2] == str(round(36 * 1.2))
    assert fields[3] == fields[4] == "&H0000EEFF"
    assert fields[5] == fields[6] == "&H33201810"
    assert fields[15] == "3"
    assert fields[18] == "8"
    assert fields[21] == str(CAPTION_LAYOUTS["9:16"].margin_top)
    assert style_line(render_ass(build_cues(WORDS), "9:16", style=style), "Devanagari")[1] == "Poppins"


def test_outline_and_none_backgrounds() -> None:
    outline = style_line(
        render_ass(build_cues(WORDS), "1:1", style=AssCaptionStyle(background="outline", position="middle")), "Default"
    )
    plain = style_line(render_ass(build_cues(WORDS), "1:1", style=AssCaptionStyle(background="none")), "Default")

    assert (outline[15], outline[18], outline[21]) == ("1", "5", "0")
    assert int(outline[16]) >= 2
    assert (plain[15], plain[16], plain[5]) == ("1", "0", "&HFF000000")


def test_large_captions_stay_inside_the_caption_band() -> None:
    style = AssCaptionStyle(size_percent=140)

    for aspect, layout in CAPTION_LAYOUTS.items():
        size = style.font_size(layout)
        assert layout.font_size <= size <= round(layout.font_size * 1.4)
        assert round(2 * size * 1.25) + 2 * layout.box_padding <= max(
            layout.band_px - layout.margin_v, layout.block_height
        ), aspect


def test_bigger_captions_wrap_sooner() -> None:
    assert cue_settings_for(None, "16:9") == CueSettings()
    assert cue_settings_for(AssCaptionStyle(size_percent=140), "9:16").max_line_chars < 42
    assert cue_settings_for(AssCaptionStyle(size_percent=80), "9:16").max_line_chars > 42


def test_invalid_styles_are_refused() -> None:
    with pytest.raises(CaptionStyleError):
        AssCaptionStyle(latin_font="Bad;Font")
    with pytest.raises(CaptionStyleError):
        AssCaptionStyle(text_colour="white")
    with pytest.raises(CaptionStyleError):
        AssCaptionStyle(size_percent=141)
    with pytest.raises(CaptionStyleError):
        AssCaptionStyle(background_opacity_percent=101)


def test_silence_is_a_mono_48k_wav_of_the_requested_length() -> None:
    info = parse_wav(silence_wav(2000))

    assert (info.sample_rate, info.channels, info.duration_ms) == (48_000, 1, 2000)


def test_silent_brand_scenes_join_the_narration_without_words() -> None:
    intro = silent_scene("brand-intro", 1500)
    spoken = silent_scene("intro", 900)

    document = assemble_narration([intro, spoken], 400)

    assert document.scenes[0].text == ""
    assert document.scenes[0].words == ()
    assert document.scenes[0].duration_ms == 1900
    assert document.scenes[1].start_ms == 1900


@pytest.mark.parametrize("duration", [0, -1, 10_001])
def test_silent_scene_lengths_are_bounded(duration: int) -> None:
    with pytest.raises(NarrationError):
        silent_scene("brand-intro", duration)
    with pytest.raises(NarrationError):
        silence_wav(duration)
