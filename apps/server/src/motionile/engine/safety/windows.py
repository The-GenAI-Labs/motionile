from typing import Final

CLASSIFIER_WINDOW_CHARS: Final = 2_000
CLASSIFIER_OVERLAP_CHARS: Final = 200
MODERATION_WINDOW_CHARS: Final = 10_000
MODERATION_OVERLAP_CHARS: Final = 200
MIN_WINDOW_CHARS: Final = 16
BREAK_SEARCH_DIVISOR: Final = 4


def validate_window(size: int, overlap: int) -> None:
    if size < MIN_WINDOW_CHARS:
        raise ValueError(f"a window has at least {MIN_WINDOW_CHARS} characters")
    if not 0 <= overlap < size // 2:
        raise ValueError("the overlap is non-negative and below half the window")


def break_before(text: str, start: int, end: int, size: int) -> int:
    floor = max(end - size // BREAK_SEARCH_DIVISOR, start + 1)
    for index in range(end, floor - 1, -1):
        if text[index - 1].isspace():
            return index
    return end


def text_windows(
    text: str, *, size: int = CLASSIFIER_WINDOW_CHARS, overlap: int = CLASSIFIER_OVERLAP_CHARS
) -> list[str]:
    validate_window(size, overlap)
    if not text:
        return []
    if len(text) <= size:
        return [text]
    windows: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            end = break_before(text, start, end, size)
        windows.append(text[start:end])
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return windows


def moderation_windows(text: str) -> list[str]:
    return text_windows(text, size=MODERATION_WINDOW_CHARS, overlap=MODERATION_OVERLAP_CHARS)
