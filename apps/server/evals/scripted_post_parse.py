import re
from dataclasses import dataclass, field
from typing import Final

from evals.scripted_reference import BOUNDARY, MARKER, block_inner, documents_in, user_text
from motionile.engine.ai.llm.models import LlmCall

NARRATION_BLOCK: Final = re.compile(rf"<narration{BOUNDARY}>\n(?P<body>.*?)\n</narration{BOUNDARY}>", re.DOTALL)
NONE_VALUE: Final = "none"


@dataclass(frozen=True, slots=True)
class ParsedScene:
    scene_id: str
    goal: str
    narration: str
    on_screen: tuple[str, ...] = ()
    key_terms: tuple[str, ...] = ()
    cites: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ParsedCall:
    context: dict[str, str]
    scenes: tuple[ParsedScene, ...]
    documents: tuple[tuple[str, str], ...]
    instructions: str
    repairing: bool
    markers: tuple[str, ...] = field(default=())

    def number(self, key: str) -> int | None:
        value = self.context.get(key, NONE_VALUE)
        return None if value == NONE_VALUE else int(value)

    def flag(self, key: str) -> bool:
        return self.context.get(key) == "yes"

    @property
    def title(self) -> str:
        return self.context.get("videoTitle", "")

    @property
    def summary(self) -> str:
        return self.context.get("videoSummary", "")

    @property
    def script(self) -> str:
        return "\n".join(scene.narration for scene in self.scenes)


def lines_of(body: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in body.splitlines():
        key, separator, value = line.partition(": ")
        if separator and key.replace("_", "").isalnum():
            found[key] = value
    return found


def scene_of(body: str) -> ParsedScene:
    fields = lines_of(body)
    on_screen = [line[2:] for line in body.splitlines() if line.startswith("- ")]
    terms = fields.get("keyTerms", "")
    cites = fields.get("cites", "")
    return ParsedScene(
        scene_id=fields.get("scene", ""),
        goal=fields.get("goal", ""),
        narration=fields.get("narration", ""),
        on_screen=tuple(on_screen),
        key_terms=tuple(term.strip() for term in terms.split(",") if term.strip()),
        cites=tuple(cite.strip() for cite in cites.split(",") if cite.strip()),
    )


def parse_call(call: LlmCall) -> ParsedCall:
    text = user_text(call)
    context = lines_of(block_inner(text, "context") or "")
    scenes = tuple(scene_of(match["body"]) for match in NARRATION_BLOCK.finditer(text))
    documents = tuple((item.chunk_id, item.text) for item in documents_in(text))
    instructions = block_inner(text, "revision_instructions") or ""
    markers = tuple(dict.fromkeys(MARKER.findall(instructions) + MARKER.findall(" ".join(t for _, t in documents))))
    return ParsedCall(context, scenes, documents, instructions, block_inner(text, "issues") is not None, markers)
