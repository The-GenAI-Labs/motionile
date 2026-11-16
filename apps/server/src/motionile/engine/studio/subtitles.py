import math
import re
from collections.abc import Mapping, Sequence
from typing import Final

from motionile.engine.studio.document import Clip, ColorToken, FontName, TextAlign, TextBackground, Transform

MS_PER_CENTISECOND: Final = 10
CENTISECONDS_PER_SECOND: Final = 100
CENTISECONDS_PER_MINUTE: Final = 60 * CENTISECONDS_PER_SECOND
CENTISECONDS_PER_HOUR: Final = 60 * CENTISECONDS_PER_MINUTE
REFERENCE_SIDE: Final = 1080
FULL_ALPHA: Final = 255
CONTROL_CHARACTERS: Final = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]")
LINE_BREAKS: Final = re.compile(r"\r\n|\r|\n")
FONT_FAMILIES: Final[Mapping[FontName, str]] = {"sans": "Geist", "mono": "Geist Mono", "display": "Space Grotesk"}
COLOR_TOKENS: Final[Mapping[ColorToken, str]] = {
    "text": "#F2F2F3",
    "muted": "#8A8A93",
    "accent": "#FAFAFA",
    "ink": "#0B0B0D",
    "paper": "#F5F4EF",
    "brand": "#FF5A1F",
    "lime": "#D7F96B",
    "lilac": "#DCD4FF",
    "sky": "#C5E4FF",
    "peach": "#FFD9C9",
    "sun": "#FFE873",
}
STYLE_NAMES: Final[Mapping[TextBackground, str]] = {"none": "Plain", "outline": "Outline", "box": "Box"}
ALIGNMENTS: Final[Mapping[TextAlign, int]] = {"left": 4, "center": 5, "right": 6}
SAFE_REPLACEMENTS: Final = {"\\": chr(0x29F5), "{": chr(0xFF5B), "}": chr(0xFF5D)}
DEFAULT_TRANSFORM: Final = Transform()
CAPTION_TRANSFORM: Final = Transform(y=0.85)


BOX_ALPHA: Final = 0x66


def ass_colour(hex_colour: str) -> str:
    red, green, blue = hex_colour[1:3], hex_colour[3:5], hex_colour[5:7]
    return f"&H{blue}{green}{red}&".upper()


def style_colour(hex_colour: str, alpha: int) -> str:
    red, green, blue = hex_colour[1:3], hex_colour[3:5], hex_colour[5:7]
    return f"&H{alpha:02X}{blue}{green}{red}".upper()


def ass_time(milliseconds: int, *, round_up: bool) -> str:
    centiseconds = -(-milliseconds // MS_PER_CENTISECOND) if round_up else milliseconds // MS_PER_CENTISECOND
    hours, remainder = divmod(centiseconds, CENTISECONDS_PER_HOUR)
    minutes, remainder = divmod(remainder, CENTISECONDS_PER_MINUTE)
    seconds, hundredths = divmod(remainder, CENTISECONDS_PER_SECOND)
    return f"{hours:d}:{minutes:02d}:{seconds:02d}.{hundredths:02d}"


def escape_ass_text(content: str) -> str:
    cleaned = CONTROL_CHARACTERS.sub("", content)
    safe = "".join(SAFE_REPLACEMENTS.get(character, character) for character in cleaned)
    return "\\N".join(LINE_BREAKS.split(safe))


def scaled_size(size: int, width: int, height: int, scale: float) -> int:
    return max(1, round(size * min(width, height) / REFERENCE_SIDE * scale))


def style_lines(width: int, height: int) -> list[str]:
    outline = max(2, round(3 * min(width, height) / REFERENCE_SIDE))
    padding = max(4, round(12 * min(width, height) / REFERENCE_SIDE))
    box = style_colour(COLOR_TOKENS["ink"], BOX_ALPHA)
    shared = "0,0,0,0,100,100,0,0"
    return [
        f"Style: Plain,Geist,48,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,{shared},1,0,0,5,0,0,0,1",
        f"Style: Outline,Geist,48,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,{shared},1,{outline},0,5,0,0,0,1",
        f"Style: Box,Geist,48,&H00FFFFFF,&H00FFFFFF,{box},{box},{shared},3,{padding},0,5,0,0,0,1",
    ]


def header(width: int, height: int) -> list[str]:
    return [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        *style_lines(width, height),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]


def override_tags(clip: Clip, width: int, height: int) -> str:
    text = clip.text
    if text is None:
        raise ValueError("a text clip needs text")
    transform = clip.transform or (CAPTION_TRANSFORM if clip.kind == "caption" else DEFAULT_TRANSFORM)
    x = round(transform.x * width)
    y = round(transform.y * height)
    alpha = round((1.0 - transform.opacity) * FULL_ALPHA)
    rotation = -transform.rotation
    tags = [
        f"\\an{ALIGNMENTS[text.align]}",
        f"\\pos({x},{y})",
        f"\\fn{FONT_FAMILIES[text.font]}",
        f"\\fs{scaled_size(text.size, width, height, 1.0)}",
        f"\\fscx{round(transform.scale * 100)}",
        f"\\fscy{round(transform.scale * 100)}",
        f"\\b{text.weight}",
        f"\\1c{ass_colour(COLOR_TOKENS[text.color])}",
        f"\\alpha&H{alpha:02X}&",
        f"\\frz{rotation:.2f}" if not math.isclose(rotation, 0.0) else "\\frz0",
    ]
    if clip.fade_in_ms or clip.fade_out_ms:
        tags.append(f"\\fad({clip.fade_in_ms},{clip.fade_out_ms})")
    return "{" + "".join(tags) + "}"


def dialogue(clip: Clip, width: int, height: int) -> str:
    text = clip.text
    if text is None:
        raise ValueError("a text clip needs text")
    start = ass_time(clip.start_ms, round_up=False)
    end = ass_time(clip.end_ms, round_up=True)
    style = STYLE_NAMES[text.background]
    return (
        f"Dialogue: 0,{start},{end},{style},,0,0,0,,{override_tags(clip, width, height)}{escape_ass_text(text.content)}"
    )


def render_track_subtitles(clips: Sequence[Clip], width: int, height: int) -> str:
    lines = [*header(width, height), *(dialogue(clip, width, height) for clip in clips if clip.text is not None)]
    return "\n".join(lines) + "\n"
