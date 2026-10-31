import re
from dataclasses import dataclass
from typing import Final

from motionile.engine.ai.rag.document import DocumentBlock
from motionile.engine.ai.rag.text import clean_text, collapse_spaces

FENCE_OPEN: Final = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*([^\s`]*)")
ATX_HEADING: Final = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
SETEXT_UNDERLINE: Final = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
THEMATIC_BREAK: Final = re.compile(r"^ {0,3}(?:(?:\*[ \t]*){3,}|(?:_[ \t]*){3,}|(?:-[ \t]*){3,})$")
LIST_MARKER: Final = re.compile(r"^(\s{0,12})(?:[-*+]|\d{1,9}[.)])[ \t]+(.*)$")
BLOCKQUOTE: Final = re.compile(r"^ {0,3}(?:>[ \t]?)+")
HTML_COMMENT: Final = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
FRONT_MATTER: Final = re.compile(r"\A---[ \t]*\n.*?\n---[ \t]*(?:\n|\Z)", re.DOTALL)
MARKDOWN_SIGNAL: Final = re.compile(
    r"^ {0,3}#{1,6}[ \t]+\S|^ {0,3}(?:`{3,}|~{3,})|\[[^\]\n]{1,200}\]\([^)\s]{1,500}\)|^\s*\|.+\|\s*$",
    re.MULTILINE,
)
MAX_HEADING_CHARACTERS: Final = 300


@dataclass(frozen=True, slots=True)
class Segment:
    code: bool
    text: str
    language: str | None = None


def looks_like_markdown(text: str) -> bool:
    return MARKDOWN_SIGNAL.search(text) is not None


def closes_fence(line: str, marker: str, length: int) -> bool:
    stripped = line.strip()
    return len(stripped) >= length and set(stripped) == {marker}


def split_fences(text: str) -> list[Segment]:
    segments: list[Segment] = []
    prose: list[str] = []
    code: list[str] = []
    marker = ""
    length = 0
    language: str | None = None
    for line in text.split("\n"):
        if marker:
            if closes_fence(line, marker, length):
                segments.append(Segment(True, "\n".join(code), language))
                code = []
                marker = ""
            else:
                code.append(line)
            continue
        opening = FENCE_OPEN.match(line)
        if opening is None:
            prose.append(line)
            continue
        if prose:
            segments.append(Segment(False, "\n".join(prose)))
            prose = []
        marker = opening.group(1)[0]
        length = len(opening.group(1))
        language = opening.group(2)[:32] or None
    if marker:
        segments.append(Segment(True, "\n".join(code), language))
    if prose:
        segments.append(Segment(False, "\n".join(prose)))
    return segments


def heading_text(raw: str) -> str:
    return collapse_spaces(raw)[:MAX_HEADING_CHARACTERS]


class ProseParser:
    def __init__(self) -> None:
        self.blocks: list[DocumentBlock] = []
        self.paragraph: list[str] = []
        self.items: list[str] = []

    def flush_paragraph(self) -> None:
        lines = [line for line in self.paragraph if line]
        self.paragraph = []
        if not lines:
            return
        separator = "\n" if all(line.startswith("|") for line in lines) else " "
        text = separator.join(lines).strip()
        if text:
            self.blocks.append(DocumentBlock("paragraph", text))

    def flush_items(self) -> None:
        items = [collapse_spaces(item) for item in self.items]
        self.items = []
        text = "\n".join(f"- {item}" for item in items if item)
        if text:
            self.blocks.append(DocumentBlock("list", text))

    def flush(self) -> None:
        self.flush_paragraph()
        self.flush_items()

    def feed(self, raw_line: str) -> None:
        line = BLOCKQUOTE.sub("", raw_line).rstrip()
        stripped = line.strip()
        if not stripped:
            self.flush()
            return
        heading = ATX_HEADING.match(line)
        if heading is not None:
            self.flush()
            text = heading_text(heading.group(2))
            if text:
                self.blocks.append(DocumentBlock("heading", text, len(heading.group(1))))
            return
        underline = SETEXT_UNDERLINE.match(line)
        if underline is not None and self.paragraph and not self.items:
            text = heading_text(" ".join(self.paragraph))
            self.paragraph = []
            if text:
                self.blocks.append(DocumentBlock("heading", text, 1 if underline.group(1)[0] == "=" else 2))
            return
        if THEMATIC_BREAK.match(line):
            self.flush()
            return
        item = LIST_MARKER.match(line)
        if item is not None:
            self.flush_paragraph()
            self.items.append(item.group(2))
            return
        if self.items and raw_line[:1] in (" ", "\t"):
            self.items[-1] = f"{self.items[-1]} {stripped}"
            return
        self.flush_items()
        self.paragraph.append(stripped)


def parse_prose(text: str) -> list[DocumentBlock]:
    parser = ProseParser()
    for line in text.split("\n"):
        parser.feed(line)
    parser.flush()
    return parser.blocks


def parse_markdown(text: str) -> list[DocumentBlock]:
    cleaned = FRONT_MATTER.sub("", clean_text(text), count=1)
    blocks: list[DocumentBlock] = []
    for segment in split_fences(cleaned):
        if segment.code:
            if segment.text.strip():
                blocks.append(DocumentBlock("code", segment.text.strip("\n"), language=segment.language))
        else:
            blocks.extend(parse_prose(HTML_COMMENT.sub("", segment.text)))
    return blocks


def parse_plain_text(text: str) -> list[DocumentBlock]:
    paragraphs = re.split(r"\n[ \t]*\n+", clean_text(text))
    blocks: list[DocumentBlock] = []
    for paragraph in paragraphs:
        lines = [collapse_spaces(line) for line in paragraph.split("\n")]
        joined = "\n".join(line for line in lines if line)
        if joined:
            blocks.append(DocumentBlock("paragraph", joined))
    return blocks


def first_heading(blocks: list[DocumentBlock]) -> str | None:
    for block in blocks:
        if block.kind == "heading" and block.level == 1:
            return block.text
    return None
