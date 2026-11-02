from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from motionile.engine.ai.memory import RecallCandidate, rank_and_pack, token_cost

NOW = datetime(2026, 10, 31, 12, 0, tzinfo=UTC)
WIDE = 10_000


def candidate(
    content: str, *, similarity: float | None = None, age_days: float = 0.0, identifier: UUID | None = None
) -> RecallCandidate:
    return RecallCandidate(identifier or uuid4(), "preference", content, NOW - timedelta(days=age_days), similarity)


def contents(candidates: list[RecallCandidate], *, budget: int = WIDE, limit: int = 10) -> list[str]:
    recalled = rank_and_pack(candidates, now=NOW, token_budget=budget, limit=limit)
    return [item.content for item in recalled.items]


def test_a_more_similar_memory_ranks_first() -> None:
    assert contents([candidate("far", similarity=0.1), candidate("near", similarity=0.9)]) == ["near", "far"]


def test_a_newer_memory_wins_between_equally_similar_ones() -> None:
    ranked = contents([candidate("old", similarity=0.5, age_days=200), candidate("new", similarity=0.5)])

    assert ranked == ["new", "old"]


def test_recency_alone_orders_memories_without_a_similarity() -> None:
    assert contents([candidate("old", age_days=90), candidate("new", age_days=1)]) == ["new", "old"]


def test_similarity_outweighs_a_moderate_age_difference() -> None:
    ranked = contents([candidate("stale but relevant", similarity=0.95, age_days=60), candidate("fresh", age_days=0)])

    assert ranked == ["stale but relevant", "fresh"]


def test_negative_similarity_is_not_a_penalty() -> None:
    assert contents([candidate("opposite", similarity=-0.9), candidate("plain", age_days=1)])[0] == "opposite"


def test_the_limit_caps_the_count() -> None:
    assert len(contents([candidate(f"memory {n}", similarity=n / 10) for n in range(6)], limit=2)) == 2


def test_the_token_budget_caps_the_total_and_skips_what_does_not_fit() -> None:
    big = candidate("x" * 600, similarity=0.99)
    small = candidate("short one", similarity=0.5)
    budget = token_cost(small.content) + 1

    recalled = rank_and_pack([big, small], now=NOW, token_budget=budget, limit=5)

    assert [item.content for item in recalled.items] == ["short one"]
    assert recalled.total_tokens <= budget


def test_a_zero_budget_recalls_nothing() -> None:
    assert contents([candidate("anything", similarity=1.0)], budget=0) == []


def test_duplicate_identifiers_are_counted_once() -> None:
    identifier = uuid4()

    recalled = rank_and_pack(
        [candidate("same", identifier=identifier, similarity=0.9), candidate("same", identifier=identifier)],
        now=NOW,
        token_budget=1_000,
        limit=5,
    )

    assert recalled.ids == (identifier,)


def test_equal_scores_are_ordered_deterministically() -> None:
    first = candidate("a", identifier=UUID(int=1))
    second = candidate("b", identifier=UUID(int=2))

    forward = rank_and_pack([first, second], now=NOW, token_budget=1_000, limit=5).ids
    backward = rank_and_pack([second, first], now=NOW, token_budget=1_000, limit=5).ids

    assert forward == backward


def test_each_item_carries_its_token_count() -> None:
    recalled = rank_and_pack([candidate("Likes short videos.")], now=NOW, token_budget=1_000, limit=5)

    assert recalled.items[0].token_count == token_cost("Likes short videos.")


def test_the_scored_copy_of_a_memory_wins_over_its_recency_only_copy() -> None:
    identifier = uuid4()
    scored = candidate("same", identifier=identifier, similarity=0.9)
    recent = candidate("same", identifier=identifier)
    other = candidate("other", similarity=0.5)

    assert rank_and_pack([scored, recent, other], now=NOW, token_budget=1_000, limit=5).ids[0] == identifier
    assert rank_and_pack([recent, scored, other], now=NOW, token_budget=1_000, limit=5).ids[0] == identifier
