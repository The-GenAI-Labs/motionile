from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

from motionile.engine.ai.memory.models import MemoryKindName, RecalledMemories, RecalledMemory
from motionile.engine.ai.rag.tokens import estimate_tokens

SIMILARITY_WEIGHT: Final = 0.7
RECENCY_WEIGHT: Final = 0.3
RECENCY_HALF_LIFE_DAYS: Final = 45.0
LINE_OVERHEAD_TOKENS: Final = 4
SECONDS_PER_DAY: Final = 86_400.0


@dataclass(frozen=True, slots=True)
class RecallCandidate:
    id: UUID
    kind: MemoryKindName
    content: str
    updated_at: datetime
    similarity: float | None = None


def token_cost(content: str) -> int:
    return estimate_tokens(content) + LINE_OVERHEAD_TOKENS


def recency_of(updated_at: datetime, now: datetime) -> float:
    age_days = max(0.0, (now - updated_at).total_seconds() / SECONDS_PER_DAY)
    return 0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS)


def similarity_of(candidate: RecallCandidate) -> float:
    return max(0.0, candidate.similarity) if candidate.similarity is not None else 0.0


def score_of(candidate: RecallCandidate, now: datetime) -> float:
    return SIMILARITY_WEIGHT * similarity_of(candidate) + RECENCY_WEIGHT * recency_of(candidate.updated_at, now)


def rank_and_pack(
    candidates: Sequence[RecallCandidate], *, now: datetime, token_budget: int, limit: int
) -> RecalledMemories:
    unique: dict[UUID, RecallCandidate] = {}
    for candidate in candidates:
        known = unique.get(candidate.id)
        if known is None or similarity_of(candidate) > similarity_of(known):
            unique[candidate.id] = candidate
    ordered = sorted(
        unique.values(),
        key=lambda candidate: (-score_of(candidate, now), -candidate.updated_at.timestamp(), str(candidate.id)),
    )
    chosen: list[RecalledMemory] = []
    remaining = token_budget
    for candidate in ordered:
        if len(chosen) >= limit:
            break
        cost = token_cost(candidate.content)
        if cost > remaining:
            continue
        remaining -= cost
        chosen.append(RecalledMemory(candidate.id, candidate.kind, candidate.content, cost))
    return RecalledMemories.of(chosen)
