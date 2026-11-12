from motionile.engine.audio.models import WordTiming
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.audio.subtitles import AssCaptionStyle, Cue, CueSettings, build_cues
from motionile.engine.brand import BrandTokens
from motionile.engine.render.runtime.manifest import brand_font

DEFAULT_LATIN_FONT = "Geist"
DEFAULT_DEVANAGARI_FONT = "Noto Sans Devanagari"


def narration_cues(narration: NarrationDocument, settings: CueSettings | None = None) -> tuple[Cue, ...]:
    words: list[WordTiming] = []
    boundaries: list[int] = []
    for scene in narration.scenes:
        if words and scene.words:
            boundaries.append(len(words))
        words.extend(WordTiming(word.text, word.start_ms, word.end_ms) for word in scene.words)
    return build_cues(words, settings=settings, forced_breaks=boundaries)


def caption_style(brand: BrandTokens | None) -> AssCaptionStyle | None:
    if brand is None:
        return None
    style = brand.caption_style
    font = brand_font(style.font)
    scripts = font.scripts if font is not None else ()
    latin = font.family if font is not None and "latin" in scripts else DEFAULT_LATIN_FONT
    devanagari = font.family if font is not None and "devanagari" in scripts else DEFAULT_DEVANAGARI_FONT
    return AssCaptionStyle(
        latin_font=latin,
        devanagari_font=devanagari,
        size_percent=style.size_percent,
        text_colour=style.text_color,
        background=style.background,
        background_colour=style.background_color,
        background_opacity_percent=style.background_opacity_percent,
        position=style.position,
    )
