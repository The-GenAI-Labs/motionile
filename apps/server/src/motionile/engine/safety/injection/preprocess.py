import math
from collections.abc import Callable, Sequence
from typing import Final

WINDOW_TOKENS: Final = 510
OVERLAP_TOKENS: Final = 64
MALICIOUS_LABEL: Final = 1

type Offsets = Sequence[tuple[int, int]]
type OffsetEncoder = Callable[[str], Offsets]


def without_whitespace(text: str) -> tuple[str, list[int]]:
    kept: list[str] = []
    positions: list[int] = []
    for position, character in enumerate(text):
        if not character.isspace():
            kept.append(character)
            positions.append(position)
    return "".join(kept), positions


def preprocess_for_promptguard(text: str, encode_offsets: OffsetEncoder) -> str:
    cleaned, positions = without_whitespace(text)
    if not cleaned:
        return ""
    parts: list[str] = []
    for start, end in encode_offsets(cleaned):
        if end <= start or start >= len(positions):
            continue
        original = positions[start]
        if parts and original > 0 and text[original - 1].isspace():
            parts.append(" ")
        parts.append(cleaned[start:end])
    return "".join(parts)


def token_windows(ids: Sequence[int], *, size: int = WINDOW_TOKENS, overlap: int = OVERLAP_TOKENS) -> list[list[int]]:
    if size < 1 or not 0 <= overlap < size:
        raise ValueError("a token window is positive and longer than its overlap")
    if not ids:
        return []
    step = size - overlap
    last_start = max(len(ids) - overlap, 1)
    return [list(ids[start : start + size]) for start in range(0, last_start, step)]


def softmax_probability(logits: Sequence[float], label: int = MALICIOUS_LABEL, temperature: float = 1.0) -> float:
    if not logits or not 0 <= label < len(logits) or temperature <= 0:
        raise ValueError("logits must include the label and the temperature must be positive")
    scaled = [value / temperature for value in logits]
    peak = max(scaled)
    exponentials = [math.exp(value - peak) for value in scaled]
    return exponentials[label] / sum(exponentials)


def max_score(scores: Sequence[float]) -> float:
    return max(scores, default=0.0)
