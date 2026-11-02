from collections.abc import Sequence
from typing import Final

from motionile.engine.ai.claims import filter_sentences
from motionile.engine.ai.material import SourceMaterial
from motionile.engine.ai.rag.overlap import NarrationSegment, SourcePassage, find_verbatim_overlaps

MIN_OVERLAP_WORDS: Final = 12
PROBE_ID: Final = "text"


def passages_of(sources: Sequence[SourceMaterial]) -> list[SourcePassage]:
    return [SourcePassage(source.chunk_id, source.text) for source in sources]


def longest_overlap(text: str, passages: Sequence[SourcePassage], min_words: int = MIN_OVERLAP_WORDS) -> int:
    if not text.strip() or not passages:
        return 0
    findings = find_verbatim_overlaps([NarrationSegment(PROBE_ID, text)], passages, min_words=min_words)
    return max((finding.run_length for finding in findings), default=0)


def remove_overlapping_sentences(
    text: str, passages: Sequence[SourcePassage], min_words: int = MIN_OVERLAP_WORDS
) -> str:
    if longest_overlap(text, passages, min_words) == 0:
        return text
    kept = filter_sentences(text, lambda sentence: longest_overlap(sentence, passages, min_words) == 0)
    return kept if longest_overlap(kept, passages, min_words) == 0 else ""
