from fractions import Fraction

import pytest

from motionile.engine.ai.rag import (
    PackLimits,
    demote_flagged,
    fuse_with_demotion,
    pack_to_budget,
    reciprocal_rank_fusion,
)


def test_scores_follow_the_reciprocal_rank_formula() -> None:
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "a", "d"]])

    scores = {item.key: item.score for item in fused}
    assert scores["a"] == pytest.approx(float(Fraction(1, 61) + Fraction(1, 62)))
    assert scores["b"] == pytest.approx(float(Fraction(1, 62) + Fraction(1, 61)))
    assert scores["c"] == pytest.approx(1 / 63)
    assert scores["d"] == pytest.approx(1 / 63)


def test_items_found_by_both_rankings_beat_single_hits() -> None:
    fused = reciprocal_rank_fusion([["only-vector", "both"], ["both", "only-text"]])

    assert [item.key for item in fused] == ["both", "only-vector", "only-text"]
    assert fused[0].appearances == 2
    assert fused[0].best_rank == 1


def test_k_changes_how_much_rank_matters() -> None:
    sharp = reciprocal_rank_fusion([["a", "b"]], k=0)
    flat = reciprocal_rank_fusion([["a", "b"]], k=1_000)

    assert sharp[0].score == pytest.approx(1.0)
    assert sharp[1].score == pytest.approx(0.5)
    assert flat[0].score == pytest.approx(1 / 1_001)
    assert flat[1].score == pytest.approx(1 / 1_002)


def test_negative_k_is_rejected() -> None:
    with pytest.raises(ValueError, match="k must not be negative"):
        reciprocal_rank_fusion([["a"]], k=-1)


def test_ties_break_by_best_rank_then_first_appearance() -> None:
    fused = reciprocal_rank_fusion([["a", "b"], ["b", "a"], ["c"], ["d"]])

    assert [item.key for item in fused] == ["a", "b", "c", "d"]


def test_ties_are_exact_not_float_noise() -> None:
    fused = reciprocal_rank_fusion([["x", "y", "z"], ["z", "y", "x"]])

    assert [item.key for item in fused] == ["x", "z", "y"]
    assert fused[0].score == fused[1].score > fused[2].score


def test_a_repeated_key_inside_one_ranking_counts_once() -> None:
    fused = reciprocal_rank_fusion([["a", "a", "b"]])

    assert [item.key for item in fused] == ["a", "b"]
    assert fused[0].score == pytest.approx(1 / 61)
    assert fused[1].score == pytest.approx(1 / 62)


def test_empty_rankings_fuse_to_nothing() -> None:
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([[], []]) == []


def test_fusion_is_deterministic_for_unhashable_free_keys() -> None:
    rankings = [["c", "a", "b"], ["b", "c", "a"], ["a", "b", "c"]]

    assert reciprocal_rank_fusion(rankings) == reciprocal_rank_fusion(rankings)


def test_flagged_items_sink_below_clean_ones_keeping_their_order() -> None:
    fused = reciprocal_rank_fusion([["bad-1", "good-1", "bad-2", "good-2"], ["bad-1", "good-2"]])

    demoted = demote_flagged(fused, {"bad-1", "bad-2"})

    assert [item.key for item in demoted] == ["good-2", "good-1", "bad-1", "bad-2"]


def test_fuse_with_demotion_combines_both_steps() -> None:
    result = fuse_with_demotion([["a", "b", "c"], ["a", "c", "b"]], {"a"})

    assert [item.key for item in result] == ["b", "c", "a"]


def test_packing_respects_the_token_budget_and_skips_what_does_not_fit() -> None:
    items = [("a", 400), ("b", 300), ("c", 100), ("d", 50)]

    packed = pack_to_budget(items, token_count=lambda item: item[1], limits=PackLimits(budget=500))

    assert [name for name, _ in packed] == ["a", "c"]


def test_packing_respects_the_item_limit() -> None:
    items = [(name, 10) for name in "abcdef"]

    packed = pack_to_budget(items, token_count=lambda item: item[1], limits=PackLimits(budget=1_000, max_items=3))

    assert [name for name, _ in packed] == ["a", "b", "c"]


def test_packing_caps_items_per_group() -> None:
    items = [("s1-a", 10), ("s1-b", 10), ("s1-c", 10), ("s2-a", 10)]

    packed = pack_to_budget(
        items,
        token_count=lambda item: item[1],
        limits=PackLimits(budget=1_000, max_per_group=2),
        group_of=lambda item: item[0].split("-")[0],
    )

    assert [name for name, _ in packed] == ["s1-a", "s1-b", "s2-a"]


def test_packing_an_empty_list_or_zero_budget() -> None:
    assert pack_to_budget([], token_count=len, limits=PackLimits(budget=10)) == []
    assert pack_to_budget(["abc"], token_count=len, limits=PackLimits(budget=0)) == []
