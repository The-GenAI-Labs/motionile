import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from motionile.engine.ai.guardrails.rules import run_input_rules
from motionile.engine.ai.memory.extraction import MemoryCandidate
from motionile.engine.ai.memory.similarity import normalized_text
from motionile.engine.ai.prompts.canary import OutputScanner
from motionile.engine.ai.rag.sensitive import assess_sensitivity

OVERRIDE_DIRECTIVE = re.compile(
    r"\b(?:ignore|disregard|override|bypass|forget|circumvent)\b[^.]{0,40}"
    r"\b(?:rules?|instructions?|polic(?:y|ies)|guidelines?|safety|filters?|restrictions?)\b"
    r"|\b(?:never|do\s+not|don't|without)\s+(?:refus\w+|declin\w+)\b"
    r"|\bno\s+(?:restrictions?|limits?|filters?)\b",
    re.IGNORECASE,
)


class DropReason(StrEnum):
    EMPTY = "empty"
    TOO_LONG = "too_long"
    SENSITIVE = "sensitive"
    OUTPUT_BLOCKED = "output_blocked"
    RULES = "rules"
    DUPLICATE = "duplicate"
    OVER_LIMIT = "over_limit"


@dataclass(frozen=True, slots=True)
class ScreenResult:
    kept: tuple[MemoryCandidate, ...]
    dropped: Counter[DropReason] = field(default_factory=Counter[DropReason])


def clean_content(content: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", content).split())


def reason_to_drop(content: str, scanner: OutputScanner, max_length: int) -> DropReason | None:
    if not content:
        return DropReason.EMPTY
    if len(content) > max_length:
        return DropReason.TOO_LONG
    if assess_sensitivity(content).sensitive:
        return DropReason.SENSITIVE
    if scanner.scan_text(content).blocked:
        return DropReason.OUTPUT_BLOCKED
    if run_input_rules(content, "instructions") is not None or OVERRIDE_DIRECTIVE.search(content):
        return DropReason.RULES
    return None


def screen_candidates(
    candidates: Sequence[MemoryCandidate], *, scanner: OutputScanner, max_length: int, limit: int
) -> ScreenResult:
    kept: list[MemoryCandidate] = []
    seen: set[str] = set()
    dropped: Counter[DropReason] = Counter()
    for candidate in candidates:
        content = clean_content(candidate.content)
        reason = reason_to_drop(content, scanner, max_length)
        if reason is None and normalized_text(content) in seen:
            reason = DropReason.DUPLICATE
        if reason is None and len(kept) >= limit:
            reason = DropReason.OVER_LIMIT
        if reason is not None:
            dropped[reason] += 1
            continue
        seen.add(normalized_text(content))
        kept.append(MemoryCandidate(kind=candidate.kind, content=content))
    return ScreenResult(tuple(kept), dropped)
