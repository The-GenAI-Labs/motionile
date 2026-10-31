import math
from collections.abc import Sequence
from enum import StrEnum
from typing import Final

MILLI: Final = 1_000


class Disposition(StrEnum):
    NEW = "new"
    MERGED = "merged"
    SUPPRESSED = "suppressed"


def cosine_similarity(first: Sequence[float], second: Sequence[float]) -> float:
    if len(first) != len(second):
        raise ValueError("vectors must have the same dimensions")
    dot = sum(a * b for a, b in zip(first, second, strict=True))
    norm = math.sqrt(sum(a * a for a in first)) * math.sqrt(sum(b * b for b in second))
    if norm == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / norm))


def threshold_of(milli: int) -> float:
    return milli / MILLI


def disposition_of(live_similarity: float | None, rejected_similarity: float | None, threshold: float) -> Disposition:
    if rejected_similarity is not None and rejected_similarity >= threshold:
        return Disposition.SUPPRESSED
    if live_similarity is not None and live_similarity >= threshold:
        return Disposition.MERGED
    return Disposition.NEW


def normalized_text(content: str) -> str:
    return " ".join(content.lower().split())
