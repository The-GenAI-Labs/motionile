import json
import re
from collections.abc import Sequence
from typing import Final, cast

from motionile.engine.ai.scenes.models import SCENE_MODULE_V2_VERSION

VISUAL_BRIEF_LINE: Final = re.compile(r"^visualBrief: (?P<brief>.*)$", re.MULTILINE)
LIBRARY_FIXTURES: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("library-3d", re.compile(r"\b3d\b|three-dimensional", re.IGNORECASE)),
    ("library-icon", re.compile(r"\blottie\b|animated icon", re.IGNORECASE)),
    ("library-chart", re.compile(r"\b(?:animated|bar|line|donut) chart\b", re.IGNORECASE)),
    ("library-equation", re.compile(r"typeset (?:equation|formula)|\bkatex\b", re.IGNORECASE)),
    ("library-particles", re.compile(r"\bparticles?\b", re.IGNORECASE)),
    ("library-sketch", re.compile(r"hand-drawn|\bsketch", re.IGNORECASE)),
    ("library-pattern", re.compile(r"\bgenerative\b|flow field", re.IGNORECASE)),
)


def visual_briefs(blocks: Sequence[str]) -> list[str]:
    return [match["brief"] for block in blocks for match in VISUAL_BRIEF_LINE.finditer(block)]


def library_fixture_for(blocks: Sequence[str]) -> str | None:
    for brief in visual_briefs(blocks):
        for name, pattern in LIBRARY_FIXTURES:
            if pattern.search(brief):
                return name
    return None


def as_scene_module_v2(text: str) -> str:
    try:
        raw = cast("object", json.loads(text))
    except ValueError:
        return text
    if not isinstance(raw, dict):
        return text
    document = cast("dict[str, object]", raw)
    if document.get("version") == SCENE_MODULE_V2_VERSION:
        return text
    upgraded = {**document, "version": SCENE_MODULE_V2_VERSION}
    upgraded.setdefault("libraries", [])
    upgraded.setdefault("components", [])
    return json.dumps(upgraded, ensure_ascii=False)
