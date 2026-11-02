import re
from collections.abc import Callable, Collection, Iterable
from typing import Final

NUMBER: Final = re.compile(r"(?<![\w.])\d+(?:[,\u202f]\d{3})*(?:\.\d+)?(?![\w])")
SENTENCE_SPLIT: Final = re.compile(r"(?<=[.!?\u3002\u0964])\s+|\n+")
THOUSANDS: Final = re.compile(r"[,\u202f]")
SECONDS_PER_MINUTE: Final = 60
BLANK_RUNS: Final = re.compile(r"\n{3,}")


def normalise_number(raw: str) -> str:
    digits = THOUSANDS.sub("", raw)
    if "." in digits:
        digits = digits.rstrip("0").rstrip(".")
    stripped = digits.lstrip("0")
    return stripped or "0"


def numbers_in(text: str) -> set[str]:
    return {normalise_number(match.group()) for match in NUMBER.finditer(text)}


def duration_numbers(total_seconds: int) -> set[str]:
    minutes, seconds = divmod(total_seconds, SECONDS_PER_MINUTE)
    found = {str(total_seconds), str(minutes), str(seconds)}
    if seconds >= SECONDS_PER_MINUTE // 2:
        found.add(str(minutes + 1))
    return found


def unsupported_numbers(text: str, corpus: str, extra: Collection[str] = ()) -> list[str]:
    allowed = numbers_in(corpus) | set(extra)
    found = [normalise_number(match.group()) for match in NUMBER.finditer(text)]
    return sorted({number for number in found if number not in allowed})


def sentences_of(text: str) -> list[str]:
    return [part.strip() for part in SENTENCE_SPLIT.split(text) if part.strip()]


def filter_sentences(text: str, keep: Callable[[str], bool]) -> str:
    lines: list[str] = []
    for line in text.split("\n"):
        kept = [sentence for sentence in sentences_of(line) if keep(sentence)]
        if kept:
            lines.append(" ".join(kept))
        elif not line.strip():
            lines.append("")
    return BLANK_RUNS.sub("\n\n", "\n".join(lines)).strip()


def drop_sentences_with(text: str, numbers: Iterable[str]) -> str:
    blocked = set(numbers)
    if not blocked:
        return text
    return filter_sentences(text, lambda sentence: not (numbers_in(sentence) & blocked))
