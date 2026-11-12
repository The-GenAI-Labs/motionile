import hashlib
import re
from collections.abc import Mapping, Sequence
from typing import Final

from motionile.engine.safety.types import MILLI_SCALE, MODERATION_CATEGORIES, TEXT_ONLY_CATEGORIES, ModerationScores

FAKE_MODERATION_PROVIDER: Final = "fake"
FAKE_MODERATION_MODEL: Final = "fake-moderation"
UNAVAILABLE_MARKER: Final = "mo-fake-moderation:unavailable"
BASELINE_SCORE: Final = 0.0001
SCORE_MARKER = re.compile(r"mo-fake-moderation:(?P<category>[a-z/-]{4,40}):(?P<milli>\d{1,4})")
KNOWN_CATEGORIES: Final = frozenset(MODERATION_CATEGORIES)
IMAGE_CATEGORIES: Final = tuple(category for category in MODERATION_CATEGORIES if category not in TEXT_ONLY_CATEGORIES)


def marked_scores(text: str) -> dict[str, float]:
    scores: dict[str, float] = {}
    for match in SCORE_MARKER.finditer(text):
        category = match["category"]
        if category in KNOWN_CATEGORIES:
            scores[category] = max(scores.get(category, 0.0), min(int(match["milli"]), MILLI_SCALE) / MILLI_SCALE)
    return scores


def fake_scores(text: str, categories: Sequence[str], applied: str) -> ModerationScores:
    if UNAVAILABLE_MARKER in text:
        return ModerationScores.unavailable(FAKE_MODERATION_MODEL)
    marked = marked_scores(text)
    scores = {category: marked.get(category, BASELINE_SCORE) for category in categories}
    request_id = "modr-fake-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]
    return ModerationScores(
        flagged=bool(marked),
        scores=scores,
        applied_types=dict.fromkeys(categories, (applied,)),
        model=FAKE_MODERATION_MODEL,
        request_id=request_id,
    )


class FakeModerator:
    def __init__(self, scripted: Mapping[str, ModerationScores] | None = None) -> None:
        self._scripted = dict(scripted or {})

    @property
    def name(self) -> str:
        return FAKE_MODERATION_PROVIDER

    async def moderate_texts(self, texts: Sequence[str]) -> list[ModerationScores]:
        return [self._scripted.get(text) or fake_scores(text, MODERATION_CATEGORIES, "text") for text in texts]

    async def moderate_image(self, data: bytes, media_type: str, caption: str | None) -> ModerationScores:
        del media_type
        digest = hashlib.sha256(data).hexdigest()
        if digest in self._scripted:
            return self._scripted[digest]
        marker_text = data.decode("latin-1") + (caption or "")
        return fake_scores(marker_text, IMAGE_CATEGORIES, "image")
