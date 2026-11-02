import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

TAG_NAME: Final = re.compile(r"[A-Za-z][^\s/>]*")
ATTRIBUTE: Final = re.compile(r"""[\s/]*[^\s/>][^\s/>=]*(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]*))?""")
RAW_TEXT_END: Final = {
    name: re.compile(rf"</{name}\b", re.IGNORECASE) for name in ("script", "style", "textarea", "title", "xmp")
}
VOID_ELEMENTS: Final = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
BREAKOUT_ELEMENTS: Final = frozenset(
    {
        "b",
        "big",
        "blockquote",
        "body",
        "br",
        "center",
        "code",
        "dd",
        "div",
        "dl",
        "dt",
        "em",
        "embed",
        "font",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "head",
        "hr",
        "i",
        "img",
        "li",
        "listing",
        "menu",
        "meta",
        "nobr",
        "ol",
        "p",
        "pre",
        "ruby",
        "s",
        "small",
        "span",
        "strike",
        "strong",
        "sub",
        "sup",
        "table",
        "tt",
        "u",
        "ul",
        "var",
    }
)
FOREIGN_ROOTS: Final = frozenset({"svg", "math"})
COMMENT_OPEN: Final = "<!--"
COMMENT_CLOSE: Final = "-->"
CDATA_OPEN: Final = "<![CDATA["
CDATA_CLOSE: Final = "]]>"


class MarkupViolation(StrEnum):
    TOO_MANY_ELEMENTS = "elements"
    TOO_DEEP = "depth"
    TOO_MANY_ATTRIBUTES = "attributes"


@dataclass(frozen=True, slots=True)
class MarkupLimits:
    max_elements: int
    max_depth: int
    max_attributes: int
    max_tags: int


@dataclass(frozen=True, slots=True)
class MarkupReport:
    violation: MarkupViolation | None
    elements: int


class MarkupScan:
    def __init__(self, text: str, limits: MarkupLimits, *, xml: bool) -> None:
        self.text = text
        self.limits = limits
        self.xml = xml
        self.position = 0
        self.elements = 0
        self.tags = 0
        self.open: list[str] = []

    def run(self) -> MarkupReport:
        text = self.text
        while (start := text.find("<", self.position)) >= 0 and start + 1 < len(text):
            self.position = start + 1
            violation = self._token(start, text[start + 1])
            if violation is not None or self.position < 0:
                return MarkupReport(violation, self.elements)
        return MarkupReport(None, self.elements)

    def _token(self, start: int, marker: str) -> MarkupViolation | None:
        if marker == "/":
            return self._end_tag(start)
        if marker in {"!", "?"}:
            self._skip_declaration(start)
            return None
        return self._start_tag(start)

    def _skip_declaration(self, start: int) -> None:
        text = self.text
        if text.startswith(COMMENT_OPEN, start):
            terminator, width = COMMENT_CLOSE, len(COMMENT_CLOSE)
            offset = start + len(COMMENT_OPEN)
        elif text.startswith(CDATA_OPEN, start):
            terminator, width = CDATA_CLOSE, len(CDATA_CLOSE)
            offset = start + len(CDATA_OPEN)
        else:
            terminator, width = ">", 1
            offset = start + 2
        end = text.find(terminator, offset)
        self.position = end + width if end >= 0 else -1

    def _end_tag(self, start: int) -> MarkupViolation | None:
        self.tags += 1
        if self.tags > self.limits.max_tags:
            return MarkupViolation.TOO_MANY_ELEMENTS
        match = TAG_NAME.match(self.text, start + 2)
        end = self.text.find(">", start + 2)
        self.position = end + 1 if end >= 0 else -1
        if match is not None:
            name = match.group().lower()
            if name in self.open:
                while self.open.pop() != name:
                    continue
        return None

    def _start_tag(self, start: int) -> MarkupViolation | None:
        text = self.text
        match = TAG_NAME.match(text, start + 1)
        if match is None:
            return None
        self.elements += 1
        self.tags += 1
        if self.elements > self.limits.max_elements or self.tags > self.limits.max_tags:
            return MarkupViolation.TOO_MANY_ELEMENTS
        position = match.end()
        attributes = 0
        while (attribute := ATTRIBUTE.match(text, position)) is not None:
            attributes += 1
            if attributes > self.limits.max_attributes:
                return MarkupViolation.TOO_MANY_ATTRIBUTES
            position = attribute.end()
        end = text.find(">", position)
        if end < 0:
            self.position = -1
            return None
        self.position = end + 1
        return self._open(match.group().lower(), text[position:end])

    def _open(self, name: str, remainder: str) -> MarkupViolation | None:
        if name in VOID_ELEMENTS or self._self_closed(name, remainder):
            return None
        raw_end = RAW_TEXT_END.get(name)
        if raw_end is not None:
            closing = raw_end.search(self.text, self.position)
            self.position = closing.start() if closing is not None else -1
            return None
        self.open.append(name)
        return MarkupViolation.TOO_DEEP if len(self.open) > self.limits.max_depth else None

    def _self_closed(self, name: str, remainder: str) -> bool:
        if "/" not in remainder:
            return False
        if self.xml:
            return True
        return name not in BREAKOUT_ELEMENTS and not FOREIGN_ROOTS.isdisjoint((name, *self.open))


def scan_markup(text: str, limits: MarkupLimits, *, xml: bool = False) -> MarkupReport:
    return MarkupScan(text, limits, xml=xml).run()
