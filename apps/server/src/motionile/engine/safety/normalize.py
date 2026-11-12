import unicodedata
from typing import Final

LINE_FEED: Final = "\n"
TAB: Final = "\t"
ZERO_WIDTH_NON_JOINER: Final = "\N{ZERO WIDTH NON-JOINER}"
ZERO_WIDTH_JOINER: Final = "\N{ZERO WIDTH JOINER}"
JOINERS: Final = frozenset({ZERO_WIDTH_NON_JOINER, ZERO_WIDTH_JOINER})
VIRAMA_COMBINING_CLASS: Final = 9
STRIPPED_CATEGORIES: Final = frozenset({"Cc", "Cf", "Co", "Cs", "Cn"})
LINE_BREAKS: Final = frozenset(
    {
        "\r",
        "\x0b",
        "\x0c",
        "\x1c",
        "\x1d",
        "\x1e",
        "\x85",
        "\N{LINE SEPARATOR}",
        "\N{PARAGRAPH SEPARATOR}",
    }
)
INVISIBLE_CODEPOINT_RANGES: Final[tuple[tuple[int, int], ...]] = (
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x2800, 0x2800),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFFA0, 0xFFA0),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)


def is_listed_invisible(character: str) -> bool:
    codepoint = ord(character)
    return any(start <= codepoint <= end for start, end in INVISIBLE_CODEPOINT_RANGES)


def is_letter_or_mark(character: str) -> bool:
    return unicodedata.category(character)[0] in {"L", "M"}


def is_stripped(character: str) -> bool:
    if character in {LINE_FEED, TAB}:
        return False
    return unicodedata.category(character) in STRIPPED_CATEGORIES or is_listed_invisible(character)


def unify_line_breaks(text: str) -> str:
    unified = text.replace("\r\n", LINE_FEED)
    return "".join(LINE_FEED if character in LINE_BREAKS else character for character in unified)


def joiner_is_meaningful(previous: str | None, following: str | None) -> bool:
    if previous is None or following is None:
        return False
    return unicodedata.combining(previous) == VIRAMA_COMBINING_CLASS and is_letter_or_mark(following)


def strip_invisible(text: str) -> str:
    visible = [character for character in text if character in JOINERS or not is_stripped(character)]
    kept: list[str] = []
    for index, character in enumerate(visible):
        if character in JOINERS:
            previous = kept[-1] if kept else None
            following = visible[index + 1] if index + 1 < len(visible) else None
            if not joiner_is_meaningful(previous, following):
                continue
        kept.append(character)
    return "".join(kept)


def normalize_untrusted(text: str) -> str:
    folded = unicodedata.normalize("NFKC", unify_line_breaks(text))
    return unicodedata.normalize("NFKC", strip_invisible(folded))
