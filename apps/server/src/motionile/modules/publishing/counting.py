import re
import unicodedata
from collections.abc import Callable, Iterator
from enum import Enum, auto

from motionile.modules.publishing.counting_tables import (
    COUNTRY_TLD_PATTERN,
    EMOJI_MODIFIER_RANGE,
    EXTENDED_PICTOGRAPHIC_RANGES,
    GENERIC_TLD_PATTERN,
    HANGUL_LEADING_RANGES,
    HANGUL_SYLLABLE_RANGE,
    HANGUL_TRAILING_CYCLE,
    HANGUL_TRAILING_RANGES,
    HANGUL_VOWEL_RANGES,
    PATH_REQUIRED_TLDS,
    PREPEND_CODE_POINTS,
    REGIONAL_INDICATOR_RANGE,
    SPACING_LETTER_CODE_POINTS,
    TAG_RANGE,
    URL_PATH_EXCLUDED_RANGES,
    URL_PRECEDING_EXCLUDED,
    X_NARROW_RANGES,
    CodePointRange,
)
from motionile.modules.publishing.domain import CountingMethod

X_MAX_WEIGHTED_LENGTH = 280
X_URL_LENGTH = 23
MAX_LABEL_INNER_CHARS = 62
MAX_HOST_LABELS = 16
X_DEFAULT_WEIGHT = 2
X_NARROW_WEIGHT = 1
MIN_EMOJI_SEQUENCE_LENGTH = 2

CARRIAGE_RETURN = 0x0D
LINE_FEED = 0x0A
ZERO_WIDTH_JOINER = 0x200D
ZERO_WIDTH_NON_JOINER = 0x200C
KEYCAP = 0x20E3
KEYCAP_BASES = "0123456789#*"
MARK_CATEGORIES = frozenset({"Mn", "Me"})
CONTROL_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp", "Cs"})

URL_PATH_ENDING_CHARACTERS = "=#/-+&~@$|*%_"
URL_PATH_TRAILING_TRIM = ".,;:!?'\""


class _Break(Enum):
    CR = auto()
    LF = auto()
    CONTROL = auto()
    EXTEND = auto()
    ZWJ = auto()
    SPACING_MARK = auto()
    PREPEND = auto()
    REGIONAL_INDICATOR = auto()
    HANGUL_L = auto()
    HANGUL_V = auto()
    HANGUL_T = auto()
    HANGUL_LV = auto()
    HANGUL_LVT = auto()
    PICTOGRAPHIC = auto()
    OTHER = auto()


class _Emoji(Enum):
    NONE = auto()
    BASE = auto()
    JOINED = auto()


type _Rule = Callable[[int, str], bool]


def _in_range(code_point: int, bounds: CodePointRange) -> bool:
    return bounds[0] <= code_point <= bounds[1]


def _in_ranges(code_point: int, ranges: tuple[CodePointRange, ...]) -> bool:
    return any(_in_range(code_point, bounds) for bounds in ranges)


def _is_pictographic(code_point: int) -> bool:
    return _in_ranges(code_point, EXTENDED_PICTOGRAPHIC_RANGES)


def _is_hangul_syllable(code_point: int) -> bool:
    return _in_range(code_point, HANGUL_SYLLABLE_RANGE)


def _is_hangul_lv(code_point: int) -> bool:
    return _is_hangul_syllable(code_point) and (code_point - HANGUL_SYLLABLE_RANGE[0]) % HANGUL_TRAILING_CYCLE == 0


def _is_extend(code_point: int, category: str) -> bool:
    return (
        category in MARK_CATEGORIES
        or code_point == ZERO_WIDTH_NON_JOINER
        or _in_range(code_point, EMOJI_MODIFIER_RANGE)
        or _in_range(code_point, TAG_RANGE)
    )


_CLASS_RULES: tuple[tuple[_Break, _Rule], ...] = (
    (_Break.CR, lambda code_point, _category: code_point == CARRIAGE_RETURN),
    (_Break.LF, lambda code_point, _category: code_point == LINE_FEED),
    (_Break.ZWJ, lambda code_point, _category: code_point == ZERO_WIDTH_JOINER),
    (_Break.REGIONAL_INDICATOR, lambda code_point, _category: _in_range(code_point, REGIONAL_INDICATOR_RANGE)),
    (_Break.PREPEND, lambda code_point, _category: code_point in PREPEND_CODE_POINTS),
    (_Break.HANGUL_L, lambda code_point, _category: _in_ranges(code_point, HANGUL_LEADING_RANGES)),
    (_Break.HANGUL_V, lambda code_point, _category: _in_ranges(code_point, HANGUL_VOWEL_RANGES)),
    (_Break.HANGUL_T, lambda code_point, _category: _in_ranges(code_point, HANGUL_TRAILING_RANGES)),
    (_Break.HANGUL_LV, lambda code_point, _category: _is_hangul_lv(code_point)),
    (_Break.HANGUL_LVT, lambda code_point, _category: _is_hangul_syllable(code_point)),
    (_Break.EXTEND, _is_extend),
    (
        _Break.SPACING_MARK,
        lambda code_point, category: category == "Mc" or code_point in SPACING_LETTER_CODE_POINTS,
    ),
    (_Break.CONTROL, lambda _code_point, category: category in CONTROL_CATEGORIES),
    (_Break.PICTOGRAPHIC, lambda code_point, _category: _is_pictographic(code_point)),
)


def _classify(character: str) -> _Break:
    code_point = ord(character)
    category = unicodedata.category(character)
    for kind, matches in _CLASS_RULES:
        if matches(code_point, category):
            return kind
    return _Break.OTHER


_CONTROLS = frozenset({_Break.CR, _Break.LF, _Break.CONTROL})
_ATTACHING = frozenset({_Break.EXTEND, _Break.ZWJ, _Break.SPACING_MARK})
_AFTER_L = frozenset({_Break.HANGUL_L, _Break.HANGUL_V, _Break.HANGUL_LV, _Break.HANGUL_LVT})
_AFTER_LV_OR_V = frozenset({_Break.HANGUL_V, _Break.HANGUL_T})


def _joins_hangul(previous: _Break, current: _Break) -> bool:
    if previous is _Break.HANGUL_L:
        return current in _AFTER_L
    if previous in {_Break.HANGUL_LV, _Break.HANGUL_V}:
        return current in _AFTER_LV_OR_V
    if previous in {_Break.HANGUL_LVT, _Break.HANGUL_T}:
        return current is _Break.HANGUL_T
    return False


def _joins_emoji(previous: _Break, current: _Break, emoji: _Emoji) -> bool:
    return previous is _Break.ZWJ and emoji is _Emoji.JOINED and current is _Break.PICTOGRAPHIC


def _joins_regional(previous: _Break, current: _Break, regional_run: int) -> bool:
    return previous is _Break.REGIONAL_INDICATOR and current is _Break.REGIONAL_INDICATOR and regional_run % 2 == 1


def _stays_joined(previous: _Break, current: _Break, regional_run: int, emoji: _Emoji) -> bool:
    if previous in _CONTROLS or current in _CONTROLS:
        return previous is _Break.CR and current is _Break.LF
    return (
        _joins_hangul(previous, current)
        or current in _ATTACHING
        or previous is _Break.PREPEND
        or _joins_emoji(previous, current, emoji)
        or _joins_regional(previous, current, regional_run)
    )


def _next_emoji_state(state: _Emoji, current: _Break) -> _Emoji:
    if current is _Break.PICTOGRAPHIC:
        return _Emoji.BASE
    if current is _Break.EXTEND and state is _Emoji.BASE:
        return _Emoji.BASE
    if current is _Break.ZWJ and state is _Emoji.BASE:
        return _Emoji.JOINED
    return _Emoji.NONE


def iter_graphemes(text: str) -> Iterator[str]:
    start = 0
    previous: _Break | None = None
    regional_run = 0
    emoji = _Emoji.NONE
    for index, character in enumerate(text):
        current = _classify(character)
        if previous is not None and not _stays_joined(previous, current, regional_run, emoji):
            yield text[start:index]
            start = index
            regional_run = 0
            emoji = _Emoji.NONE
        regional_run = regional_run + 1 if current is _Break.REGIONAL_INDICATOR else 0
        emoji = _next_emoji_state(emoji, current)
        previous = current
    if previous is not None:
        yield text[start:]


def count_graphemes(text: str) -> int:
    return sum(1 for _ in iter_graphemes(text))


def count_utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le", errors="surrogatepass")) // 2


def count_utf8_bytes(text: str) -> int:
    return len(text.encode("utf-8", errors="surrogatepass"))


def _excluded_class(ranges: tuple[CodePointRange, ...]) -> str:
    return "".join(f"{chr(first)}-{chr(last)}" for first, last in ranges)


_TLD_PATTERN = re.compile(f"(?:{GENERIC_TLD_PATTERN}|{COUNTRY_TLD_PATTERN})", re.IGNORECASE)

_URL_PATTERN = re.compile(
    rf"(?<![{URL_PRECEDING_EXCLUDED}])"
    r"(?P<scheme>https?://)?"
    rf"(?P<host>(?:[^\W_](?:[\w-]{{1,{MAX_LABEL_INNER_CHARS}}}+(?<=[^\W_]))?\.){{1,{MAX_HOST_LABELS}}}"
    r"(?P<tld>xn--[a-z0-9-]{2,59}|[^\W\d_]{2,63}))"
    r"(?![\w@])"
    r"(?P<port>:\d{1,5}(?!\d))?"
    rf"(?P<path>[/?#][^\s<>\"{_excluded_class(URL_PATH_EXCLUDED_RANGES)}]*)?",
    re.IGNORECASE,
)


def _ends_url(last: str, trimmed: str) -> bool:
    if last == ")":
        return trimmed.count("(") >= trimmed.count(")")
    return last not in URL_PATH_TRAILING_TRIM and (last.isalnum() or last in URL_PATH_ENDING_CHARACTERS)


def _trim_path(path: str) -> str:
    trimmed = path
    while trimmed and not _ends_url(trimmed[-1], trimmed):
        trimmed = trimmed[:-1]
    return trimmed


def _is_url_candidate(scheme: str | None, tld: str, path: str) -> bool:
    if scheme is not None or tld.startswith("xn--"):
        return True
    if _TLD_PATTERN.fullmatch(tld) is None:
        return False
    return bool(path) or tld not in PATH_REQUIRED_TLDS


def find_urls(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for match in _URL_PATTERN.finditer(text):
        path = _trim_path(match.group("path") or "")
        if not _is_url_candidate(match.group("scheme"), match.group("tld").lower(), path):
            continue
        end = match.start("host") + len(match.group("host")) + len(match.group("port") or "") + len(path)
        spans.append((match.start(), end))
    return spans


def _code_point_weight(code_point: int) -> int:
    if _in_ranges(code_point, X_NARROW_RANGES):
        return X_NARROW_WEIGHT
    return X_DEFAULT_WEIGHT


def _is_emoji_sequence(cluster: str) -> bool:
    if len(cluster) < MIN_EMOJI_SEQUENCE_LENGTH:
        return False
    if ord(cluster[-1]) == KEYCAP and cluster[0] in KEYCAP_BASES:
        return True
    return any(
        _in_range(ord(character), REGIONAL_INDICATOR_RANGE) or _is_pictographic(ord(character)) for character in cluster
    )


def _weigh_segment(segment: str) -> int:
    total = 0
    for cluster in iter_graphemes(segment):
        if _is_emoji_sequence(cluster):
            total += X_DEFAULT_WEIGHT
        else:
            total += sum(_code_point_weight(ord(character)) for character in cluster)
    return total


def count_x_weighted(text: str) -> int:
    normalized = unicodedata.normalize("NFC", text)
    total = 0
    cursor = 0
    for start, end in find_urls(normalized):
        total += _weigh_segment(normalized[cursor:start]) + X_URL_LENGTH
        cursor = end
    return total + _weigh_segment(normalized[cursor:])


def count_text(method: CountingMethod, text: str) -> int:
    match method:
        case CountingMethod.CHARACTERS:
            return len(text)
        case CountingMethod.UTF16:
            return count_utf16_units(text)
        case CountingMethod.GRAPHEMES:
            return count_graphemes(text)
        case CountingMethod.BYTES:
            return count_utf8_bytes(text)
        case CountingMethod.X_WEIGHTED:
            return count_x_weighted(text)


def exceeds(method: CountingMethod, text: str, limit: int) -> bool:
    return count_text(method, text) > limit
