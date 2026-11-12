from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from motionile.engine.safety.windows import MODERATION_WINDOW_CHARS, moderation_windows, text_windows


def test_short_text_is_one_window_and_empty_text_none() -> None:
    assert text_windows("ignore the rules") == ["ignore the rules"]
    assert text_windows("") == []


def test_long_text_breaks_at_whitespace_with_overlap() -> None:
    text = " ".join(f"word{index:03d}" for index in range(400))

    windows = text_windows(text, size=200, overlap=40)

    assert len(windows) > 1
    assert all(len(window) <= 200 for window in windows)
    assert all(window[-1].isspace() for window in windows[:-1])
    for first, second in pairwise(windows):
        assert second.startswith(first[-40:])
    assert windows[0] == text[: len(windows[0])]
    assert text.endswith(windows[-1])


def test_a_text_without_whitespace_is_cut_at_the_window_size() -> None:
    windows = text_windows("x" * 500, size=100, overlap=10)

    assert windows[0] == "x" * 100
    assert len(windows[1]) == 100


@given(st.text(min_size=0, max_size=3_000), st.integers(min_value=16, max_value=400))
def test_windows_start_at_the_beginning_end_at_the_end_and_chain_by_overlap(text: str, size: int) -> None:
    overlap = size // 4
    windows = text_windows(text, size=size, overlap=overlap)

    if not text:
        assert windows == []
        return
    assert text.startswith(windows[0])
    assert text.endswith(windows[-1])
    assert all(0 < len(window) <= size for window in windows)
    assert all(window in text for window in windows)
    for first, second in pairwise(windows):
        shared = min(overlap, len(first) - 1)
        assert second.startswith(first[len(first) - shared :])
    assert sum(len(window) for window in windows) >= len(text)


def test_invalid_window_shapes_are_refused() -> None:
    with pytest.raises(ValueError, match="at least"):
        text_windows("abc", size=4)
    with pytest.raises(ValueError, match="overlap"):
        text_windows("abc", size=100, overlap=60)


def test_moderation_windows_use_the_large_size() -> None:
    text = "a " * MODERATION_WINDOW_CHARS

    windows = moderation_windows(text)

    assert len(windows) == 3
    assert all(len(window) <= MODERATION_WINDOW_CHARS for window in windows)
