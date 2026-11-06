import re
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final

NUMBER: Final = re.compile(r"(?<![\w.])\d+(?:[,\u202f]\d{3})*(?:\.\d+)?(?![\w])")
SENTENCE_SPLIT: Final = re.compile(r"(?<=[.!?\u3002\u0964])\s+|\n+")
THOUSANDS: Final = re.compile(r"[,\u202f]")
SECONDS_PER_MINUTE: Final = 60
BLANK_RUNS: Final = re.compile(r"\n{3,}")
WHITESPACE: Final = re.compile(r"\s+")
QUOTE_CHARACTERS: Final = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u00ab": '"',
        "\u00bb": '"',
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
    }
)
ENDORSEMENT_PATTERNS: Final[Mapping[str, re.Pattern[str]]] = MappingProxyType(
    {
        "award": re.compile(r"\baward(?:s|ed|-winning)?\b"),
        "best-selling": re.compile(r"\bbest[- ]?sell(?:ing|er|ers)\b"),
        "number-one": re.compile(r"(?:\bnumber one\b|\bno\. ?1\b|#1\b)"),
        "top-rated": re.compile(r"\b(?:top|highly|best)[- ]rated\b"),
        "star-rating": re.compile(r"\b(?:five|5|4\.\d|4)[- ]stars?\b|\bstar ratings?\b"),
        "trusted-by": re.compile(r"\b(?:trusted|loved|used|chosen|preferred|relied on) by\b"),
        "testimonial": re.compile(r"\btestimonials?\b"),
        "reviews": re.compile(r"\b(?:customer|user|rave|glowing|positive|great|stellar) reviews?\b"),
        "customers-say": re.compile(r"\b(?:customers|users|clients|people|experts) (?:say|said|agree)\b"),
        "endorsed": re.compile(r"\b(?:endorsed|endorsements?|recommended by|approved by)\b"),
        "certified": re.compile(r"\bcertified\b"),
        "proven": re.compile(r"\b(?:clinically|scientifically) proven\b|\bproven to\b"),
        "guaranteed": re.compile(r"\bguarantee(?:d|s)?\b"),
        "first-ever": re.compile(r"\b(?:world'?s first|first[- ]ever|the first and only)\b"),
        "market-leading": re.compile(r"\b(?:industry|market)[- ]leading\b|\bleader in\b"),
    }
)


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


def comparable_text(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).translate(QUOTE_CHARACTERS).casefold()
    return WHITESPACE.sub(" ", folded).strip()


def endorsement_terms(text: str) -> set[str]:
    comparable = comparable_text(text)
    return {term for term, pattern in ENDORSEMENT_PATTERNS.items() if pattern.search(comparable)}


def unsupported_endorsements(text: str, corpus: str) -> list[str]:
    return sorted(endorsement_terms(text) - endorsement_terms(corpus))


@dataclass(frozen=True, slots=True)
class QuoteInput:
    text: str
    speaker: str


@dataclass(frozen=True, slots=True)
class ClaimInputs:
    user_text: str
    chunks: Mapping[str, str] = field(default_factory=dict[str, str])
    web: Mapping[str, str] = field(default_factory=dict[str, str])
    quotes: tuple[QuoteInput, ...] = ()
    allowed_numbers: frozenset[str] = frozenset()

    @property
    def corpus(self) -> str:
        return "\n".join([self.user_text, *self.chunks.values(), *self.web.values()])
