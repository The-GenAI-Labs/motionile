import re
from collections.abc import Mapping
from typing import Final

DATA_TAGS: tuple[str, ...] = (
    "user_query",
    "storyboard_edit",
    "revision_instructions",
    "feedback_comment",
    "narration",
    "previous_attempt",
    "issues",
    "context",
    "reference_document",
    "user_memory",
    "user_skill",
)

TAG_ATTRIBUTES: Final[Mapping[str, frozenset[str]]] = {
    "reference_document": frozenset({"id", "source", "heading", "flagged"}),
    "user_skill": frozenset({"name"}),
}
MAX_ATTRIBUTE_CHARACTERS: Final = 200
ATTRIBUTE_ESCAPES: Final = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}

JOINERS = "[\u200c\u200d]*"
OPENERS = r"(?:<|\uff1c|\ufe64|&lt;|&#0*60;|&#x0*3c;)"
TAG_NAMES = "|".join(JOINERS.join(re.escape(character) for character in tag) for tag in DATA_TAGS)
TAG_LIKE = re.compile(rf"({OPENERS})(?=\s*{JOINERS}/?\s*{JOINERS}(?:{TAG_NAMES})(?![a-z0-9]))", re.IGNORECASE)
INVISIBLE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u00ad\u200b\u200e\u200f\u202a-\u202e"
    r"\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e007f]"
)
WHITESPACE_RUN = re.compile(r"\s+")
SAFE_OPENER = "\u2039"


def neutralize(text: str) -> str:
    return TAG_LIKE.sub(SAFE_OPENER, INVISIBLE.sub("", text))


def escape_attribute(value: str) -> str:
    collapsed = WHITESPACE_RUN.sub(" ", neutralize(value)).strip()[:MAX_ATTRIBUTE_CHARACTERS]
    return "".join(ATTRIBUTE_ESCAPES.get(character, character) for character in collapsed)


def render_attributes(tag: str, attributes: Mapping[str, str]) -> str:
    allowed = TAG_ATTRIBUTES.get(tag, frozenset())
    parts: list[str] = []
    for name, value in attributes.items():
        if name not in allowed:
            raise ValueError(f"attribute {name} is not allowed on {tag}")
        parts.append(f' {name}="{escape_attribute(value)}"')
    return "".join(parts)


def delimit(tag: str, text: str, *, attributes: Mapping[str, str] | None = None) -> str:
    if tag not in DATA_TAGS:
        raise ValueError(f"unknown data tag: {tag}")
    rendered = render_attributes(tag, attributes) if attributes else ""
    return f"<{tag}{rendered}>\n{neutralize(text)}\n</{tag}>"
