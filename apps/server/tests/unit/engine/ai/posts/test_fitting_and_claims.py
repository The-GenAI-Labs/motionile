import pytest

from motionile.engine.ai.claims import (
    drop_sentences_with,
    duration_numbers,
    normalise_number,
    numbers_in,
    unsupported_numbers,
)
from motionile.engine.ai.fitting import (
    ELLIPSIS,
    clean_hashtag,
    clean_hashtags,
    compose_text,
    single_line,
    strip_characters,
    trim_to_limit,
)


def utf8(text: str) -> int:
    return len(text.encode("utf-8"))


def test_text_within_the_limit_is_returned_trimmed_of_whitespace_only() -> None:
    assert trim_to_limit("  A short caption.  ", len, 50) == "A short caption."


def test_a_long_text_is_cut_at_the_last_whole_sentence_that_fits() -> None:
    text = "First sentence is here. Second sentence follows it. Third sentence runs on and on without an end"

    result = trim_to_limit(text, len, 60)

    assert result == "First sentence is here. Second sentence follows it."
    assert len(result) <= 60


def test_a_long_text_without_sentence_ends_is_cut_at_a_word_and_marked() -> None:
    text = "one two three four five six seven eight nine ten eleven twelve"

    result = trim_to_limit(text, len, 30)

    assert result.endswith(ELLIPSIS)
    assert len(result) <= 30
    assert result.removesuffix(ELLIPSIS).rstrip().split()[-1] in text.split()


@pytest.mark.parametrize("limit", [5, 20, 33, 61])
def test_the_result_never_exceeds_a_byte_limit(limit: int) -> None:
    text = "Grüße aus München: das ist ein längerer Satz über Überraschungen und mehr"

    assert utf8(trim_to_limit(text, utf8, limit)) <= limit


def test_a_limit_smaller_than_one_word_falls_back_to_a_character_cut() -> None:
    result = trim_to_limit("extraordinarily", len, 6)

    assert result == "extra" + ELLIPSIS


def test_a_limit_too_small_for_any_text_gives_an_empty_result() -> None:
    assert trim_to_limit("anything", len, 0) == ""


def test_single_line_collapses_every_kind_of_whitespace() -> None:
    assert single_line("a \n\t b   c ") == "a b c"


def test_strip_characters_removes_only_the_listed_ones() -> None:
    assert strip_characters("a<b>c", "<>") == "abc"
    assert strip_characters("a<b>c", "") == "a<b>c"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("#Learning", "Learning"),
        ("  how it works ", "howitworks"),
        ("web3", "web3"),
        ("12345", None),
        ("#", None),
        ("!!!", None),
        ("snake_case", "snake_case"),
        ("पाइथन", "पाइथन"),
    ],
)
def test_hashtags_keep_letters_marks_and_digits_and_reject_the_rest(raw: str, expected: str | None) -> None:
    assert clean_hashtag(raw) == expected


def test_hashtags_are_deduplicated_ignoring_case_and_keep_their_order() -> None:
    assert clean_hashtags(["#Python", "python", "Code", "123", "PYTHON", "dev"]) == ["Python", "Code", "dev"]


def test_inline_hashtags_follow_the_caption_after_a_blank_line() -> None:
    assert compose_text("Hello", ["a", "b"], inline=True) == "Hello\n\n#a #b"
    assert compose_text("Hello", ["a"], inline=False) == "Hello"
    assert compose_text("Hello", [], inline=True) == "Hello"
    assert compose_text("", ["a"], inline=True) == "#a"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("10,000", "10000"), ("007", "7"), ("3.50", "3.5"), ("2.0", "2"), ("0", "0"), ("1,234.50", "1234.5")],
)
def test_numbers_are_normalised(raw: str, expected: str) -> None:
    assert normalise_number(raw) == expected


def test_numbers_in_finds_whole_numbers_only() -> None:
    assert numbers_in("In 2024 about 1,500 users and 3.5% growth, see v2 and 10x") == {"2024", "1500", "3.5"}


def test_unsupported_numbers_ignores_numbers_found_in_the_corpus_or_allowed() -> None:
    corpus = "The video covers 3 steps and 1,500 users."

    assert unsupported_numbers("3 steps, 1500 users, 42 wins, 60 seconds", corpus, {"60"}) == ["42"]


def test_duration_numbers_cover_seconds_and_minutes() -> None:
    assert {"90", "1", "30", "2"} <= duration_numbers(90)
    assert {"60", "1", "0"} <= duration_numbers(60)


def test_sentences_with_blocked_numbers_are_dropped_and_lines_survive() -> None:
    text = "Learn it fast. Over 500 people agree! Then try it.\n\nA second paragraph stays."

    assert drop_sentences_with(text, ["500"]) == "Learn it fast. Then try it.\n\nA second paragraph stays."


def test_dropping_without_blocked_numbers_returns_the_text_unchanged() -> None:
    assert drop_sentences_with("Anything 5.", []) == "Anything 5."
