import hashlib
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Final, Literal, Protocol

from pydantic import Field, StringConstraints

from motionile.engine.ai.base import AiModel
from motionile.engine.audio.models import WordTiming
from motionile.engine.audio.providers.aligner import align_words
from motionile.engine.brand.types import MAX_PRONUNCIATIONS, Pronunciation

WORD_CATEGORIES: Final = frozenset({"L", "M", "N"})
JOINERS: Final = frozenset({"\N{ZERO WIDTH NON-JOINER}", "\N{ZERO WIDTH JOINER}", "_"})
SUBSTITUTION_PREFIX: Final = "substitution"
DICTIONARY_PREFIX: Final = "dictionary"
PROVIDER_IDENTIFIER: Final = r"^[A-Za-z0-9_-]{1,128}$"

type ProviderIdentifier = Annotated[str, StringConstraints(strip_whitespace=True, pattern=PROVIDER_IDENTIFIER)]
type ModelName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class DictionaryLocator(AiModel):
    provider: Literal["elevenlabs"] = "elevenlabs"
    model: ModelName
    dictionary_id: ProviderIdentifier
    version_id: ProviderIdentifier

    @property
    def fingerprint(self) -> str:
        return f"{DICTIONARY_PREFIX}:{self.provider}:{self.dictionary_id}:{self.version_id}"


class PronunciationPlan(AiModel):
    entries: Annotated[list[Pronunciation], Field(max_length=MAX_PRONUNCIATIONS)] = Field(
        default_factory=list[Pronunciation]
    )
    dictionary: DictionaryLocator | None = None

    @property
    def is_empty(self) -> bool:
        return not self.entries


@dataclass(frozen=True, slots=True)
class DictionaryRule:
    term: str
    kind: Literal["alias", "phoneme"]
    replacement: str
    case_sensitive: bool
    whole_word: bool


@dataclass(frozen=True, slots=True)
class DictionaryRuleSet:
    rules: tuple[DictionaryRule, ...]
    skipped: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class DictionaryVersion:
    dictionary_id: str
    version_id: str
    rules_count: int


class PronunciationDictionaries(Protocol):
    @property
    def provider(self) -> str: ...

    def rules_for(self, entries: Sequence[Pronunciation], model: str) -> DictionaryRuleSet: ...

    async def create(self, name: str, rules: Sequence[DictionaryRule]) -> DictionaryVersion: ...

    async def replace_rules(self, dictionary_id: str, rules: Sequence[DictionaryRule]) -> DictionaryVersion: ...

    async def archive(self, dictionary_id: str) -> None: ...


@dataclass(frozen=True, slots=True)
class Replacement:
    start: int
    end: int
    spoken: str
    entry_index: int


@dataclass(frozen=True, slots=True)
class SubstitutedText:
    original: str
    spoken: str
    replacements: tuple[Replacement, ...]

    @property
    def changed(self) -> bool:
        return bool(self.replacements)

    @property
    def fingerprint(self) -> str | None:
        if not self.changed:
            return None
        return f"{SUBSTITUTION_PREFIX}:{hashlib.sha256(self.spoken.encode('utf-8')).hexdigest()}"


def is_word_character(character: str) -> bool:
    return character in JOINERS or unicodedata.category(character)[0] in WORD_CATEGORIES


def collapsed(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split())


def at_word_boundary(text: str, start: int, end: int) -> bool:
    before = text[start - 1] if start > 0 else None
    after = text[end] if end < len(text) else None
    return (before is None or not is_word_character(before)) and (after is None or not is_word_character(after))


def effective_order(entries: Sequence[Pronunciation]) -> list[tuple[int, Pronunciation]]:
    indexed = list(enumerate(entries))
    return sorted(indexed, key=lambda item: (-len(collapsed(item[1].term)), item[0]))


def candidates(text: str, entries: Sequence[Pronunciation], *, spoken_only: bool) -> list[Replacement]:
    found: list[Replacement] = []
    for index, entry in effective_order(entries):
        if spoken_only and entry.spoken_as is None:
            continue
        term = collapsed(entry.term)
        if not term:
            continue
        pattern = re.compile(re.escape(term), 0 if entry.case_sensitive else re.IGNORECASE)
        spoken = collapsed(entry.spoken_as) if entry.spoken_as is not None else term
        for match in pattern.finditer(text):
            if entry.whole_word and not at_word_boundary(text, match.start(), match.end()):
                continue
            found.append(Replacement(match.start(), match.end(), spoken, index))
    return found


def leftmost_longest(found: Sequence[Replacement]) -> tuple[Replacement, ...]:
    ordered = sorted(found, key=lambda item: (item.start, -(item.end - item.start), item.entry_index))
    chosen: list[Replacement] = []
    cursor = 0
    for replacement in ordered:
        if replacement.start >= cursor:
            chosen.append(replacement)
            cursor = replacement.end
    return tuple(chosen)


def matching_terms(text: str, entries: Sequence[Pronunciation]) -> tuple[Replacement, ...]:
    return leftmost_longest(candidates(collapsed(text), entries, spoken_only=False))


def apply_substitutions(text: str, entries: Sequence[Pronunciation]) -> SubstitutedText:
    original = collapsed(text)
    replacements = leftmost_longest(candidates(original, entries, spoken_only=True))
    pieces: list[str] = []
    cursor = 0
    for replacement in replacements:
        pieces.extend((original[cursor : replacement.start], replacement.spoken))
        cursor = replacement.end
    pieces.append(original[cursor:])
    return SubstitutedText(original, "".join(pieces), replacements)


def word_spans(text: str) -> list[tuple[int, int]]:
    return [(match.start(), match.end()) for match in re.finditer(r"\S+", text)]


def spoken_position(substituted: SubstitutedText, position: int, *, closing: bool) -> int:
    shift = 0
    for replacement in substituted.replacements:
        if position <= replacement.start:
            break
        if position < replacement.end:
            spoken_start = replacement.start + shift
            return spoken_start + len(replacement.spoken) if closing else spoken_start
        shift += len(replacement.spoken) - (replacement.end - replacement.start)
    return position + shift


def spoken_ranges(substituted: SubstitutedText) -> list[tuple[int, int]]:
    spoken_words = word_spans(substituted.spoken)
    ranges: list[tuple[int, int]] = []
    for start, end in word_spans(substituted.original):
        low = spoken_position(substituted, start, closing=False)
        high = spoken_position(substituted, end, closing=True)
        covered = [index for index, (left, right) in enumerate(spoken_words) if left < high and right > low]
        ranges.append((covered[0], covered[-1]) if covered else (-1, -1))
    return ranges


def clusters(ranges: Sequence[tuple[int, int]]) -> list[list[int]]:
    groups: list[list[int]] = []
    reach = -1
    for index, (first, last) in enumerate(ranges):
        if groups and first != -1 and first <= reach:
            groups[-1].append(index)
        else:
            groups.append([index])
        reach = max(reach, last)
    return groups


def shared_span(words: Sequence[str], lower: int, upper: int) -> list[WordTiming]:
    weights = [max(len(word), 1) for word in words]
    total = sum(weights)
    span = max(upper - lower, 0)
    timings: list[WordTiming] = []
    consumed = 0
    for word, weight in zip(words, weights, strict=True):
        start = lower + round(span * consumed / total)
        consumed += weight
        timings.append(WordTiming(word, start, lower + round(span * consumed / total)))
    return timings


def remap_words(
    substituted: SubstitutedText, spoken_words: Sequence[WordTiming], duration_ms: int
) -> tuple[WordTiming, ...]:
    original_words = substituted.original.split()
    if not substituted.changed:
        if len(spoken_words) == len(original_words):
            return tuple(
                WordTiming(word, timing.start_ms, timing.end_ms)
                for word, timing in zip(original_words, spoken_words, strict=True)
            )
        return align_words(original_words, spoken_words, duration_ms)
    if len(spoken_words) != len(substituted.spoken.split()):
        return align_words(original_words, spoken_words, duration_ms)
    ranges = spoken_ranges(substituted)
    timings: list[WordTiming] = []
    previous_end = 0
    for group in clusters(ranges):
        firsts = [ranges[index][0] for index in group if ranges[index][0] != -1]
        lasts = [ranges[index][1] for index in group if ranges[index][1] != -1]
        if firsts and lasts:
            lower, upper = spoken_words[min(firsts)].start_ms, spoken_words[max(lasts)].end_ms
        else:
            lower = upper = previous_end
        timings.extend(shared_span([original_words[index] for index in group], lower, upper))
        previous_end = upper
    return tuple(timings)


def canonical_entries(entries: Sequence[Pronunciation]) -> str:
    rows = [
        [collapsed(entry.term), entry.spoken_as, entry.ipa, entry.case_sensitive, entry.whole_word]
        for _, entry in effective_order(entries)
    ]
    return json.dumps(rows, ensure_ascii=False, separators=(",", ":"))


def entries_sha256(entries: Sequence[Pronunciation]) -> str:
    return hashlib.sha256(canonical_entries(entries).encode("utf-8")).hexdigest()
