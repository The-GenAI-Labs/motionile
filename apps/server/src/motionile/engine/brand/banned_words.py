from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from motionile.engine.brand.pronunciation import at_word_boundary
from motionile.engine.safety.normalize import normalize_untrusted


@dataclass(frozen=True, slots=True)
class BannedMatch:
    word: str
    start: int
    end: int


def folded(text: str) -> str:
    return " ".join(normalize_untrusted(text).casefold().split())


def unique_folded(words: Sequence[str]) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    for word in words:
        key = folded(word)
        if key and key not in seen:
            seen[key] = word
    return sorted(seen.items(), key=lambda item: (-len(item[0]), item[0]))


def find_banned(text: str, words: Sequence[str]) -> list[BannedMatch]:
    haystack = folded(text)
    matches: list[BannedMatch] = []
    for needle, original in unique_folded(words):
        start = haystack.find(needle)
        while start != -1:
            end = start + len(needle)
            if at_word_boundary(haystack, start, end):
                matches.append(BannedMatch(original, start, end))
            start = haystack.find(needle, start + 1)
    return sorted(matches, key=lambda match: (match.start, -(match.end - match.start)))


def contains_banned(text: str, words: Sequence[str]) -> bool:
    return bool(find_banned(text, words))


def banned_by_field(fields: Mapping[str, str], words: Sequence[str]) -> dict[str, tuple[str, ...]]:
    found: dict[str, tuple[str, ...]] = {}
    for name, text in fields.items():
        hits = tuple(dict.fromkeys(match.word for match in find_banned(text, words)))
        if hits:
            found[name] = hits
    return found
