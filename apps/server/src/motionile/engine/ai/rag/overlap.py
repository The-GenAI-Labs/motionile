import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

WORD: Final = re.compile(r"[^\W_]+(?:['\N{RIGHT SINGLE QUOTATION MARK}][^\W_]+)*")
APOSTROPHES: Final = str.maketrans({"\N{RIGHT SINGLE QUOTATION MARK}": "'"})


@dataclass(frozen=True, slots=True)
class NarrationSegment:
    scene_id: str
    text: str


@dataclass(frozen=True, slots=True)
class SourcePassage:
    chunk_id: str
    text: str


@dataclass(frozen=True, slots=True)
class OverlapFinding:
    scene_id: str
    chunk_id: str
    run_length: int


@dataclass(frozen=True, slots=True)
class PreparedPassage:
    chunk_id: str
    words: list[str]
    index: dict[str, list[int]]


def normalized_words(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKC", text).casefold().translate(APOSTROPHES)
    return WORD.findall(folded)


def longest_run(narration: Sequence[str], source_index: dict[str, list[int]], source: Sequence[str]) -> int:
    best = 0
    for start, word in enumerate(narration):
        if len(narration) - start <= best:
            break
        for position in source_index.get(word, ()):
            if start > 0 and position > 0 and narration[start - 1] == source[position - 1]:
                continue
            length = 1
            while (
                start + length < len(narration)
                and position + length < len(source)
                and narration[start + length] == source[position + length]
            ):
                length += 1
            best = max(best, length)
    return best


def index_words(words: Sequence[str]) -> dict[str, list[int]]:
    index: dict[str, list[int]] = {}
    for position, word in enumerate(words):
        index.setdefault(word, []).append(position)
    return index


def prepare(passage: SourcePassage) -> PreparedPassage:
    words = normalized_words(passage.text)
    return PreparedPassage(passage.chunk_id, words, index_words(words))


def longest_shared_run(narration: str, source: str) -> int:
    source_words = normalized_words(source)
    return longest_run(normalized_words(narration), index_words(source_words), source_words)


def find_verbatim_overlaps(
    segments: Sequence[NarrationSegment],
    passages: Sequence[SourcePassage],
    *,
    min_words: int,
) -> list[OverlapFinding]:
    if min_words < 1:
        raise ValueError("min_words must be positive")
    prepared = [prepare(passage) for passage in passages]
    findings: list[OverlapFinding] = []
    for segment in segments:
        narration = normalized_words(segment.text)
        if len(narration) < min_words:
            continue
        for item in prepared:
            length = longest_run(narration, item.index, item.words)
            if length >= min_words:
                findings.append(OverlapFinding(segment.scene_id, item.chunk_id, length))
    return findings
