from collections.abc import Sequence
from typing import Final

from motionile.engine.ai.guardrails.rules import InputKind
from motionile.engine.ai.memory.models import UserText, UserTextSource
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit

EXTRACT_KEY: Final = "memory.extract"
EXTRACT_FIXTURE: Final = "memory-extract"
MAX_TEXT_CHARS: Final = 2_000
MAX_TEXTS: Final = 8

TAG_BY_SOURCE: Final[dict[UserTextSource, str]] = {
    "query": "user_query",
    "storyboard_edit": "storyboard_edit",
    "revision": "revision_instructions",
    "feedback": "feedback_comment",
}
GUARD_KIND_BY_SOURCE: Final[dict[UserTextSource, InputKind]] = {
    "query": "query",
    "storyboard_edit": "storyboard_edit",
    "revision": "instructions",
    "feedback": "instructions",
}


def bounded_texts(texts: Sequence[UserText]) -> list[UserText]:
    cleaned = [UserText(item.source, item.text.strip()[:MAX_TEXT_CHARS]) for item in texts]
    return [item for item in cleaned if item.text][:MAX_TEXTS]


def context_block(*, max_candidates: int, max_characters: int, boundary: DataBoundary) -> str:
    return delimit("context", f"maxCandidates: {max_candidates}\nmaxCharacters: {max_characters}", boundary=boundary)


def extraction_blocks(
    texts: Sequence[UserText], *, max_candidates: int, max_characters: int, boundary: DataBoundary
) -> list[str]:
    return [
        context_block(max_candidates=max_candidates, max_characters=max_characters, boundary=boundary),
        *(delimit(TAG_BY_SOURCE[item.source], item.text, boundary=boundary) for item in texts),
    ]
