from collections.abc import Callable, Collection, Hashable, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Final

DEFAULT_RRF_K: Final = 60


@dataclass(frozen=True, slots=True)
class Fused[K: Hashable]:
    key: K
    score: float
    best_rank: int
    appearances: int


def reciprocal_rank_fusion[K: Hashable](rankings: Sequence[Sequence[K]], *, k: int = DEFAULT_RRF_K) -> list[Fused[K]]:
    if k < 0:
        raise ValueError("k must not be negative")
    scores: dict[K, Fraction] = {}
    best: dict[K, int] = {}
    seen_count: dict[K, int] = {}
    first_seen: dict[K, tuple[int, int]] = {}
    for list_index, ranking in enumerate(rankings):
        seen: set[K] = set()
        rank = 0
        for key in ranking:
            if key in seen:
                continue
            seen.add(key)
            rank += 1
            scores[key] = scores.get(key, Fraction(0)) + Fraction(1, k + rank)
            best[key] = min(best.get(key, rank), rank)
            seen_count[key] = seen_count.get(key, 0) + 1
            first_seen.setdefault(key, (list_index, rank))
    ordered = sorted(scores, key=lambda key: (-scores[key], best[key], first_seen[key]))
    return [Fused(key, float(scores[key]), best[key], seen_count[key]) for key in ordered]


def demote_flagged[K: Hashable](items: Sequence[Fused[K]], flagged: Collection[K]) -> list[Fused[K]]:
    clean = [item for item in items if item.key not in flagged]
    suspect = [item for item in items if item.key in flagged]
    return [*clean, *suspect]


def fuse_with_demotion[K: Hashable](
    rankings: Sequence[Sequence[K]], flagged: Collection[K], *, k: int = DEFAULT_RRF_K
) -> list[Fused[K]]:
    return demote_flagged(reciprocal_rank_fusion(rankings, k=k), flagged)


@dataclass(frozen=True, slots=True)
class PackLimits:
    budget: int
    max_items: int | None = None
    max_per_group: int | None = None


def pack_to_budget[T](
    items: Sequence[T],
    *,
    token_count: Callable[[T], int],
    limits: PackLimits,
    group_of: Callable[[T], Hashable] | None = None,
) -> list[T]:
    packed: list[T] = []
    used = 0
    per_group: dict[Hashable, int] = {}
    for item in items:
        if limits.max_items is not None and len(packed) >= limits.max_items:
            break
        cost = token_count(item)
        if used + cost > limits.budget:
            continue
        if group_of is not None and limits.max_per_group is not None:
            group = group_of(item)
            if per_group.get(group, 0) >= limits.max_per_group:
                continue
            per_group[group] = per_group.get(group, 0) + 1
        packed.append(item)
        used += cost
    return packed
