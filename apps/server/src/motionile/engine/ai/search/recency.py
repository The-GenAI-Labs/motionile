import re
import unicodedata
from datetime import date
from enum import StrEnum
from typing import Final


class RecencyDecision(StrEnum):
    YES = "yes"
    NO = "no"
    UNSURE = "unsure"


YEAR: Final = re.compile(r"(?<![\d.])(1[5-9]\d{2}|20\d{2})(?![\d.])")
TIME_SENSITIVE: Final = re.compile(
    r"\b(?:latest|newest|current(?:ly)?|today|tonight|tomorrow|yesterday|now|right\s+now|recent(?:ly)?|breaking"
    r"|news|updates?|updated|upcoming|trending|this\s+(?:week|month|year|quarter|season|weekend)"
    r"|last\s+(?:week|month|year|night)|next\s+(?:week|month|year)|as\s+of|price|prices|pricing|cost\s+of"
    r"|stock\s+prices?|share\s+price|exchange\s+rate|releases?|released|release\s+date|changelog|roadmap"
    r"|live\s+scores?|standings|forecast|weather|ceo\s+of|prime\s+minister\s+of|who\s+is\s+the\s+(?:current|new)"
    r"|market\s+cap|valuation|earnings|ipo|outbreak|what'?s\s+new|new\s+(?:features?|versions?|releases?))\b"
    r"|\bv\d+(?:\.\d+)+\b|\b\d+\.\d+(?:\.\d+)?\s+(?:release|update|version|features?|changes?)\b"
    r"|\N{DEVANAGARI LETTER AA}\N{DEVANAGARI LETTER JA}\b",
    re.IGNORECASE,
)
TIMELESS: Final = re.compile(
    r"\b(?:history\s+of|origins?\s+of|ancient|medieval|renaissance|theorem|proof\s+of|law\s+of|laws\s+of"
    r"|principle\s+of|principles\s+of|photosynthesis|gravity|pythagor\w+|algebra|geometry|calculus|trigonometry"
    r"|fundamentals?|basics\s+of|introduction\s+to|intro\s+to|how\s+(?:does|do|did)\s+.{1,60}\s+work|why\s+is\s+the"
    r"|definition\s+of|meaning\s+of|etymology|mitochondria|periodic\s+table"
    r"|newton|einstein|solar\s+system|water\s+cycle|fractions?|prime\s+numbers?|mythology|grammar)\b",
    re.IGNORECASE,
)
OLD_YEAR_MARGIN: Final = 2


def fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def mentions_recent_year(text: str, today: date) -> bool:
    return any(int(year) >= today.year - 1 for year in YEAR.findall(text))


def mentions_only_old_years(text: str, today: date) -> bool:
    years = [int(year) for year in YEAR.findall(text)]
    return bool(years) and all(year <= today.year - OLD_YEAR_MARGIN for year in years)


def decide_recency_heuristics(query: str, topic: str | None, *, today: date) -> RecencyDecision:
    combined = fold(f"{query} {topic or ''}")
    if TIME_SENSITIVE.search(combined) or mentions_recent_year(combined, today):
        return RecencyDecision.YES
    if mentions_only_old_years(combined, today) or TIMELESS.search(combined):
        return RecencyDecision.NO
    return RecencyDecision.UNSURE
