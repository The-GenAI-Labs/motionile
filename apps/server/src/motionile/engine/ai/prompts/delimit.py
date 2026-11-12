import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Self

from motionile.engine.safety.normalize import normalize_untrusted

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
    "media_request",
    "format_fields",
    "brand_profile",
)
CONTEXT_TAG: Final = "context"

TAG_ATTRIBUTES: Final[Mapping[str, frozenset[str]]] = {
    "reference_document": frozenset({"id", "source", "heading", "flagged"}),
    "user_skill": frozenset({"name"}),
}
MAX_ATTRIBUTE_CHARACTERS: Final = 200
ATTRIBUTE_ESCAPES: Final = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}

BOUNDARY_ATTRIBUTE: Final = "boundary"
BOUNDARY_ANNOUNCEMENT_KEY: Final = "dataBoundary"
BOUNDARY_RANDOM_BYTES: Final = 16
BOUNDARY_SHAPE: Final = "[A-Za-z0-9_-]{22}"
BOUNDARY_VALUE: Final = re.compile(rf"\A{BOUNDARY_SHAPE}\Z")
BOUNDARY_MENTION: Final = re.compile(
    rf'(?P<prefix>{BOUNDARY_ATTRIBUTE}="|{BOUNDARY_ANNOUNCEMENT_KEY}: ){BOUNDARY_SHAPE}(?![A-Za-z0-9_-])'
)
REDACTED_BOUNDARY: Final = "-"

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


@dataclass(frozen=True, slots=True)
class DataBoundary:
    value: str

    def __post_init__(self) -> None:
        if BOUNDARY_VALUE.fullmatch(self.value) is None:
            raise ValueError("a data boundary is 22 URL-safe characters")

    @classmethod
    def new(cls) -> Self:
        return cls(secrets.token_urlsafe(BOUNDARY_RANDOM_BYTES))

    @property
    def announcement(self) -> str:
        return f"{BOUNDARY_ANNOUNCEMENT_KEY}: {self.value}"

    @property
    def attribute(self) -> str:
        return f' {BOUNDARY_ATTRIBUTE}="{self.value}"'

    def scrub(self, text: str) -> str:
        while self.value in text:
            text = text.replace(self.value, "")
        return text


def neutralize(text: str) -> str:
    return TAG_LIKE.sub(SAFE_OPENER, INVISIBLE.sub("", text))


def data_text(text: str) -> str:
    return neutralize(normalize_untrusted(text))


def escape_attribute(value: str) -> str:
    collapsed = WHITESPACE_RUN.sub(" ", data_text(value)).strip()[:MAX_ATTRIBUTE_CHARACTERS]
    return "".join(ATTRIBUTE_ESCAPES.get(character, character) for character in collapsed)


def render_attributes(tag: str, attributes: Mapping[str, str]) -> str:
    allowed = TAG_ATTRIBUTES.get(tag, frozenset())
    parts: list[str] = []
    for name, value in attributes.items():
        if name not in allowed:
            raise ValueError(f"attribute {name} is not allowed on {tag}")
        parts.append(f' {name}="{escape_attribute(value)}"')
    return "".join(parts)


def bounded_body(tag: str, body: str, boundary: DataBoundary) -> str:
    scrubbed = boundary.scrub(body)
    if tag != CONTEXT_TAG:
        return scrubbed
    return f"{boundary.announcement}\n{scrubbed}" if scrubbed else boundary.announcement


def delimit(
    tag: str,
    text: str,
    *,
    boundary: DataBoundary | None = None,
    attributes: Mapping[str, str] | None = None,
) -> str:
    if tag not in DATA_TAGS:
        raise ValueError(f"unknown data tag: {tag}")
    rendered = render_attributes(tag, attributes) if attributes else ""
    body = data_text(text)
    if boundary is None:
        return f"<{tag}{rendered}>\n{body}\n</{tag}>"
    return f"<{tag}{boundary.attribute}{rendered}>\n{bounded_body(tag, body, boundary)}\n</{tag}{boundary.attribute}>"


def block_pattern(tag: str) -> re.Pattern[str]:
    name = re.escape(tag)
    return re.compile(
        rf'\A<{name}(?: {BOUNDARY_ATTRIBUTE}="(?P<boundary>{BOUNDARY_SHAPE})")?(?P<attributes>(?: [a-z]+="[^"]*")*)>\n'
        rf'(?P<body>.*)\n</{name}(?: {BOUNDARY_ATTRIBUTE}="(?P<closing>{BOUNDARY_SHAPE})")?>\Z',
        re.DOTALL,
    )


def block_body(block: str, tag: str) -> str | None:
    match = block_pattern(tag).match(block)
    if match is None or match["boundary"] != match["closing"]:
        return None
    body = match["body"]
    if match["boundary"] is None or tag != CONTEXT_TAG:
        return body
    announcement = f"{BOUNDARY_ANNOUNCEMENT_KEY}: {match['boundary']}"
    if body == announcement:
        return ""
    return body.removeprefix(f"{announcement}\n")


def redact_boundaries(text: str) -> str:
    return BOUNDARY_MENTION.sub(lambda match: f"{match['prefix']}{REDACTED_BOUNDARY}", text)
