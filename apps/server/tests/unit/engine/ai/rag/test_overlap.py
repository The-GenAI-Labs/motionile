import pytest

from motionile.engine.ai.rag import (
    NarrationSegment,
    OverlapFinding,
    SourcePassage,
    estimate_tokens,
    find_verbatim_overlaps,
    longest_shared_run,
)

SOURCE = (
    "Tides are caused mostly by the gravitational pull of the Moon on the oceans of the Earth, "
    "and the Sun adds a smaller pull that changes the height of the water through the month."
)


def test_a_verbatim_sentence_is_found_with_its_length() -> None:
    narration = (
        "Did you know that tides are caused mostly by the gravitational pull of the Moon on the oceans? Amazing."
    )

    assert longest_shared_run(narration, SOURCE) == 14


def test_case_punctuation_and_whitespace_do_not_hide_a_copy() -> None:
    narration = "TIDES   are caused, mostly -- by the gravitational pull of the Moon!"

    assert longest_shared_run(narration, SOURCE) == 11


def test_curly_apostrophes_match_straight_ones() -> None:
    assert longest_shared_run("it\u2019s the moon\u2019s pull", "it's the moon's pull today") == 4


def test_a_paraphrase_shares_only_short_runs() -> None:
    narration = "The Moon tugs at our seas, and that tug is why the water rises and falls each day."

    assert longest_shared_run(narration, SOURCE) < 5


def test_the_longest_of_several_runs_is_reported() -> None:
    narration = "the height of the water, then later the gravitational pull of the Moon on the oceans of the Earth"

    assert longest_shared_run(narration, SOURCE) == 12


def test_no_overlap_means_zero() -> None:
    assert longest_shared_run("completely different words entirely", SOURCE) == 0
    assert longest_shared_run("", SOURCE) == 0
    assert longest_shared_run("anything", "") == 0


def test_findings_name_the_scene_the_chunk_and_the_run() -> None:
    segments = [
        NarrationSegment(
            "scene-1", "Hello there. The gravitational pull of the Moon on the oceans of the Earth matters."
        ),
        NarrationSegment("scene-2", "A fully original sentence about something else entirely, nothing copied."),
    ]
    passages = [
        SourcePassage("chunk-a", "Unrelated passage about volcanoes and magma flow beneath the crust."),
        SourcePassage("chunk-b", SOURCE),
    ]

    findings = find_verbatim_overlaps(segments, passages, min_words=8)

    assert findings == [OverlapFinding("scene-1", "chunk-b", 12)]


def test_the_threshold_is_inclusive_and_configurable() -> None:
    segments = [NarrationSegment("s", "the gravitational pull of the Moon")]
    passages = [SourcePassage("c", SOURCE)]

    assert find_verbatim_overlaps(segments, passages, min_words=6) == [OverlapFinding("s", "c", 6)]
    assert find_verbatim_overlaps(segments, passages, min_words=7) == []


def test_one_scene_can_match_several_chunks() -> None:
    segments = [NarrationSegment("s", "caused mostly by the gravitational pull of the Moon")]
    passages = [SourcePassage("c1", SOURCE), SourcePassage("c2", "x " + SOURCE.lower())]

    findings = find_verbatim_overlaps(segments, passages, min_words=5)

    assert [finding.chunk_id for finding in findings] == ["c1", "c2"]


def test_threshold_must_be_positive() -> None:
    with pytest.raises(ValueError, match="min_words"):
        find_verbatim_overlaps([], [], min_words=0)


def test_long_inputs_stay_fast() -> None:
    passage = " ".join(f"word{index % 50}" for index in range(5_000))
    narration = " ".join(f"word{index % 50}" for index in range(200))

    findings = find_verbatim_overlaps([NarrationSegment("s", narration)], [SourcePassage("c", passage)], min_words=100)

    assert findings
    assert findings[0].run_length >= 100


def test_token_estimates_are_stable() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("a") == 1
    assert estimate_tokens("abcd" * 100) == 100
    assert estimate_tokens("\u0915" * 12) == 8
