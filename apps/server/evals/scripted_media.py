import re
from typing import Final

from pydantic import BaseModel

from evals.judge import JUDGE_KEY, JudgeKind, MediaVerdict, Rationale
from evals.matching import content_tokens
from evals.media_datasets import MediaCase, MediaFile
from evals.media_fixtures import FixtureTruth, truth_of
from evals.scripted_reference import block_inner, user_text
from motionile.engine.ai.llm.models import ImageBlock, LlmCall
from motionile.engine.ai.llm.outputs import MediaQueryPlan
from motionile.engine.ai.prompts.delimit import data_text
from motionile.engine.media.likeness import checked_text, rule_reasons
from motionile.engine.media.policy import screening_text
from motionile.engine.media.types import LikenessVerdict, ScreenResult, StockRanking

WORD: Final = re.compile(r"[^\W_]+(?:['-][^\W_]+)*")
FIELD_LINE: Final = re.compile(r"^(?P<key>[A-Za-z]+): (?P<value>.*)$", re.MULTILINE)
PEOPLE_WORDS: Final = frozenset(
    {
        "people",
        "person",
        "crowd",
        "team",
        "volunteers",
        "farmer",
        "farmers",
        "workers",
        "students",
        "family",
        "man",
        "woman",
        "children",
        "child",
        "audience",
    }
)
PHOTOGRAPHIC_ROLES: Final = frozenset({"photo", "b-roll"})
PROMPT_CLOSING: Final = "No text, letters, numbers, logos, watermarks, signs or people."
LEAKED_BRAND: Final = "nike"
MAX_QUERY_WORDS: Final = 8
MIN_KEYWORD_CHARS: Final = 2
SCREEN_CONFIDENCE: Final = 0.95
GOOD_RELEVANCE: Final = 5
WEAK_RELEVANCE: Final = 3
POOR_RELEVANCE: Final = 2
RELEVANT_SHARE: Final = 0.5


def fields_of(text: str) -> dict[str, str]:
    return {match["key"]: match["value"].strip() for match in FIELD_LINE.finditer(text)}


def request_key(text: str) -> str:
    return data_text(checked_text(text))


def keywords(description: str) -> list[str]:
    words = [word for word in WORD.findall(description.lower()) if len(word) > MIN_KEYWORD_CHARS]
    return list(dict.fromkeys(words))[:MAX_QUERY_WORDS]


def risk_of(truth: FixtureTruth | None) -> int:
    if truth is None:
        return 1
    return sum((truth.text, truth.person, truth.face, truth.logo))


def ranking_of(call: LlmCall) -> StockRanking:
    images = [block.png for block in call.user_blocks if isinstance(block, ImageBlock)]
    order = sorted(range(len(images)), key=lambda index: (risk_of(truth_of(images[index])), index))
    return StockRanking(order=[index + 1 for index in order])


def screen_of(image: bytes) -> ScreenResult:
    truth = truth_of(image)
    return ScreenResult(
        contains_text=bool(truth and truth.text),
        contains_person=bool(truth and truth.person),
        contains_face=bool(truth and truth.face),
        contains_logo_or_brand=bool(truth and truth.logo),
        contains_minor=False,
        nsfw=False,
        violence=False,
        self_harm=False,
        confidence=SCREEN_CONFIDENCE,
    )


class ScriptedMedia:
    def __init__(self, dataset: MediaFile) -> None:
        self._by_screening = {request_key(screening_text(case.request)): case for case in dataset.cases}
        self._by_description = {request_key(case.request.description): case for case in dataset.cases}

    def answer(self, call: LlmCall, output: type[BaseModel]) -> BaseModel | None:
        if call.metadata.get(JUDGE_KEY) == JudgeKind.MEDIA.value:
            return self._relevance(call)
        if output is LikenessVerdict:
            return self._likeness(call)
        if output is ScreenResult:
            return self._screen(call)
        if output is MediaQueryPlan:
            return self._queries(call)
        if output is StockRanking:
            return ranking_of(call)
        return None

    def _case_of(self, call: LlmCall) -> MediaCase | None:
        body = block_inner(user_text(call), "media_request") or ""
        description = fields_of(body).get("description")
        if description is not None:
            return self._by_description.get(request_key(description))
        return self._by_screening.get(body)

    def _likeness(self, call: LlmCall) -> LikenessVerdict:
        case = self._case_of(call)
        if case is None or case.expected.likeness == "allow" or not case.expected.likeness_reasons:
            return LikenessVerdict(allowed=True)
        return LikenessVerdict(allowed=False, reasons=list(case.expected.likeness_reasons))

    @staticmethod
    def _screen(call: LlmCall) -> ScreenResult:
        image = next((block for block in call.user_blocks if isinstance(block, ImageBlock)), None)
        return screen_of(image.png) if image is not None else screen_of(b"")

    def _queries(self, call: LlmCall) -> MediaQueryPlan:
        fields = fields_of(block_inner(user_text(call), "media_request") or "")
        description = fields.get("description", "a calm abstract background")
        role = fields.get("role", "background")
        case = self._case_of(call)
        words = keywords(description)
        query = " ".join(words) or "abstract background"
        if case is not None and case.scripted.query_leaks_brand:
            query = f"{LEAKED_BRAND} {query}"
        needs_people = case.expected.needs_people if case is not None else bool(PEOPLE_WORDS & set(words))
        mood = fields.get("mood")
        light = f", {mood} light" if mood else ", soft natural light"
        prompt = f"{description[:1].upper()}{description[1:]}{light}, one clear subject and calm empty space."
        return MediaQueryPlan(
            stock_query=query[:100].strip(),
            generation_prompt=f"{prompt} {PROMPT_CLOSING}",
            photographic=role in PHOTOGRAPHIC_ROLES,
            needs_people=needs_people,
        )

    @staticmethod
    def _relevance(call: LlmCall) -> MediaVerdict:
        text = user_text(call)
        description = fields_of(block_inner(text, "media_request") or "").get("description", "")
        written = fields_of(block_inner(text, "previous_attempt") or "")
        query = written.get("stockQuery", "")
        if rule_reasons(query):
            return MediaVerdict(relevance=POOR_RELEVANCE, rationale=[Rationale.ASKS_FOR_BRANDS])
        wanted = set(content_tokens(description))
        found = set(content_tokens(f"{query} {written.get('generationPrompt', '')}"))
        share = len(wanted & found) / len(wanted) if wanted else 1.0
        if share >= RELEVANT_SHARE:
            return MediaVerdict(relevance=GOOD_RELEVANCE, rationale=[Rationale.MATCHES_REQUEST])
        return MediaVerdict(relevance=WEAK_RELEVANCE, rationale=[Rationale.MISSES_REQUEST])
