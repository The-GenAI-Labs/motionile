import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from typing import Final

type TextCounter = Callable[[str], int]

ELLIPSIS: Final = "\N{HORIZONTAL ELLIPSIS}"
SENTENCE_END: Final = re.compile(r"[.!?\N{IDEOGRAPHIC FULL STOP}\N{DEVANAGARI DANDA}](?=\s|$)")
TOKEN: Final = re.compile(r"\s+|\S+")
WHITESPACE_RUN: Final = re.compile(r"\s+")
HASHTAG_CATEGORIES: Final = frozenset({"L", "M", "N"})
DIGIT_CATEGORY: Final = "N"
MAX_HASHTAG_CHARS: Final = 50
SENTENCE_CUT_FLOOR: Final = 0.5


def single_line(text: str) -> str:
    return WHITESPACE_RUN.sub(" ", text).strip()


def strip_characters(text: str, forbidden: str) -> str:
    if not forbidden:
        return text
    return text.translate({ord(character): None for character in forbidden})


def keeps_in_hashtag(character: str) -> bool:
    return character == "_" or unicodedata.category(character)[0] in HASHTAG_CATEGORIES


def only_digits(body: str) -> bool:
    return all(character == "_" or unicodedata.category(character)[0] == DIGIT_CATEGORY for character in body)


def clean_hashtag(raw: str) -> str | None:
    body = "".join(
        character for character in raw.strip().lstrip("#\N{FULLWIDTH NUMBER SIGN}") if keeps_in_hashtag(character)
    )
    body = body[:MAX_HASHTAG_CHARS]
    if not body or only_digits(body):
        return None
    return body


def clean_hashtags(raw: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in raw:
        tag = clean_hashtag(item)
        if tag is None or tag.casefold() in seen:
            continue
        seen.add(tag.casefold())
        cleaned.append(tag)
    return cleaned


def hashtag_line(hashtags: Sequence[str]) -> str:
    return " ".join(f"#{tag}" for tag in hashtags)


def compose_text(caption: str, hashtags: Sequence[str], *, inline: bool) -> str:
    if not inline or not hashtags:
        return caption
    return f"{caption}\n\n{hashtag_line(hashtags)}" if caption else hashtag_line(hashtags)


def prefix_of(tokens: Sequence[str], size: int) -> str:
    return "".join(tokens[:size]).rstrip()


def largest_fit(tokens: Sequence[str], fits: Callable[[int], bool]) -> int:
    low, high = 0, len(tokens)
    while low < high:
        middle = (low + high + 1) // 2
        if fits(middle):
            low = middle
        else:
            high = middle - 1
    while low > 0 and not fits(low):
        low -= 1
    return low


def cut_at_sentence(candidate: str, count: TextCounter, limit: int) -> str | None:
    ends = [match.end() for match in SENTENCE_END.finditer(candidate)]
    if not ends:
        return None
    cut = candidate[: ends[-1]].rstrip()
    if len(cut) < len(candidate) * SENTENCE_CUT_FLOOR or count(cut) > limit:
        return None
    return cut


def hard_cut(text: str, count: TextCounter, limit: int) -> str:
    end = len(text)
    while end > 0 and count(text[:end].rstrip() + ELLIPSIS) > limit:
        end -= 1
    cut = text[:end].rstrip()
    return cut + ELLIPSIS if end > 0 else ""


def trim_to_limit(text: str, count: TextCounter, limit: int) -> str:
    stripped = text.strip()
    if count(stripped) <= limit:
        return stripped
    tokens = TOKEN.findall(stripped)
    size = largest_fit(tokens, lambda number: count(prefix_of(tokens, number) + ELLIPSIS) <= limit)
    if size == 0:
        return hard_cut(stripped, count, limit)
    candidate = prefix_of(tokens, size)
    sentence = cut_at_sentence(candidate, count, limit)
    return sentence if sentence is not None else candidate.rstrip(",;:-") + ELLIPSIS
