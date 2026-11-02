import re
from typing import Final
from xml.etree.ElementTree import Element

from motionile.engine.ai.rag.document import DocumentBlock, ExtractedDocument, ExtractionLimits
from motionile.engine.ai.rag.errors import LoginWallDetected, NoExtractableText
from motionile.engine.ai.rag.html_guard import guard_html
from motionile.engine.ai.rag.html_tree import (
    BOILERPLATE_TEXT_SHARE,
    Event,
    TextStats,
    has_boilerplate_label,
    is_structurally_skipped,
    measure,
    parse_html,
    tag_of,
    walk,
)
from motionile.engine.ai.rag.text import clean_text, fit_characters

WHITESPACE: Final = re.compile(r"\s+")
HEADING_TAGS: Final = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
PARAGRAPH_TAGS: Final = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "main",
        "header",
        "blockquote",
        "table",
        "dl",
        "dt",
        "dd",
        "figure",
        "figcaption",
        "details",
        "summary",
        "hr",
        "caption",
        "address",
        "fieldset",
        "body",
        "html",
    }
)
SEMANTIC_ROOTS: Final = frozenset({"article", "main"})
SCORED_TAGS: Final = frozenset({"p", "pre", "blockquote"})
LANGUAGE_CLASS: Final = re.compile(r"(?:^|\s)(?:language|lang)-([A-Za-z0-9_+#-]{1,32})(?:\s|$)")
MIN_SEMANTIC_ROOT_CHARACTERS: Final = 200
MIN_SEMANTIC_SHARE: Final = 0.5
MIN_SCORED_PARAGRAPH: Final = 25
MIN_USEFUL_CHARACTERS: Final = 80
LOGIN_FORM_CEILING: Final = 2_500
LOGIN_PHRASE_CEILING: Final = 800
PAYWALL_CEILING: Final = 4_000
MAX_TITLE_CHARACTERS: Final = 300
MAX_HEADING_CHARACTERS: Final = 300
LOGIN_PHRASES: Final = re.compile(
    r"\b(?:sign\s?in|log\s?in|login|sign\s?up|create (?:an|your) account|verify (?:that )?you are (?:a )?human"
    r"|are you a robot|captcha|access denied|enable javascript|just a moment|checking your browser"
    r"|attention required|403 forbidden|401 unauthorized|you must be (?:logged|signed) in)\b",
    re.IGNORECASE,
)
PAYWALL_PHRASES: Final = re.compile(
    r"\b(?:subscribe to (?:continue|keep) reading|to continue reading|subscribers? only|already a subscriber"
    r"|unlock this article|(?:sign|log) in to (?:read|continue|view)|members? only content)\b",
    re.IGNORECASE,
)


def squash(text: str) -> str:
    return WHITESPACE.sub(" ", clean_text(text)).strip()


def element_score(element: Element, stats: TextStats) -> float:
    length = stats.text.get(element, 0)
    if length == 0:
        return 0.0
    return length * (1 - min(1.0, stats.links.get(element, 0) / length))


def pick_semantic_root(body: Element, stats: TextStats) -> Element | None:
    candidates = [
        element
        for element in body.iter()
        if element in stats.text and (tag_of(element) in SEMANTIC_ROOTS or element.attrib.get("role") == "main")
    ]
    if not candidates:
        return None
    best = max(candidates, key=lambda element: stats.text[element])
    length = stats.text[best]
    if length >= MIN_SEMANTIC_ROOT_CHARACTERS and length >= stats.total * MIN_SEMANTIC_SHARE:
        return best
    return None


def paragraph_scores(body: Element, stats: TextStats) -> dict[Element, float]:
    scores: dict[Element, float] = {}
    for element in body.iter():
        if element not in stats.text or tag_of(element) not in SCORED_TAGS:
            continue
        length = stats.text[element]
        if length < MIN_SCORED_PARAGRAPH:
            continue
        value = 1.0 + min(length / 100, 3.0)
        parent = stats.parents.get(element)
        if parent is None:
            continue
        scores[parent] = scores.get(parent, 0.0) + value
        grandparent = stats.parents.get(parent)
        if grandparent is not None:
            scores[grandparent] = scores.get(grandparent, 0.0) + value / 2
    return scores


def pick_scored_root(body: Element, stats: TextStats) -> Element:
    scores = paragraph_scores(body, stats)
    if not scores:
        return body
    return max(
        scores, key=lambda element: scores[element] * (1 - min(1.0, stats.links[element] / max(1, stats.text[element])))
    )


def pick_content_root(body: Element, stats: TextStats) -> Element:
    semantic = pick_semantic_root(body, stats)
    return semantic if semantic is not None else pick_scored_root(body, stats)


class BlockBuilder:
    def __init__(self) -> None:
        self.blocks: list[DocumentBlock] = []
        self.inline: list[str] = []
        self.items: list[str] = []
        self.code: list[str] = []
        self.language: str | None = None
        self.pre_depth = 0
        self.li_depth = 0
        self.row: list[str] = []

    def take_inline(self) -> str:
        text = squash("".join(self.inline))
        self.inline = []
        return text

    def flush_items(self) -> None:
        if self.items:
            self.blocks.append(DocumentBlock("list", "\n".join(f"- {item}" for item in self.items)))
            self.items = []

    def flush_paragraph(self) -> None:
        text = self.take_inline()
        if text:
            self.flush_items()
            self.blocks.append(DocumentBlock("paragraph", text))

    def start(self, element: Element) -> None:
        tag = tag_of(element)
        if tag in HEADING_TAGS:
            self.flush_paragraph()
            self.flush_items()
        elif tag == "pre":
            self.flush_paragraph()
            self.flush_items()
            self.pre_depth += 1
        elif tag == "code" and self.pre_depth and self.language is None:
            match = LANGUAGE_CLASS.search(element.attrib.get("class", ""))
            self.language = match.group(1) if match else None
        elif tag in ("ul", "ol"):
            self.start_list()
        elif tag == "li":
            self.flush_paragraph()
            self.li_depth += 1
        elif tag in ("td", "th"):
            self.flush_paragraph()
        elif tag == "tr":
            self.flush_paragraph()
            self.row = []
        elif tag == "br":
            self.inline.append(" ")
        elif tag in PARAGRAPH_TAGS:
            self.flush_paragraph()
            self.flush_items()

    def start_list(self) -> None:
        if not self.li_depth:
            self.flush_paragraph()
            return
        text = self.take_inline()
        if text:
            self.items.append(text)

    def end(self, element: Element) -> None:
        tag = tag_of(element)
        if tag in HEADING_TAGS:
            text = self.take_inline()[:MAX_HEADING_CHARACTERS]
            if text:
                self.flush_items()
                self.blocks.append(DocumentBlock("heading", text, HEADING_TAGS[tag]))
        elif tag == "pre":
            self.pre_depth = max(0, self.pre_depth - 1)
            if not self.pre_depth:
                text = clean_text("".join(self.code)).strip("\n")
                if text.strip():
                    self.blocks.append(DocumentBlock("code", text, language=self.language))
                self.code = []
                self.language = None
        elif tag == "li":
            self.li_depth = max(0, self.li_depth - 1)
            text = self.take_inline()
            if text:
                self.items.append(text)
        elif tag in ("td", "th"):
            text = self.take_inline()
            if text:
                self.row.append(text)
        elif tag == "tr":
            if self.row:
                self.flush_items()
                self.blocks.append(DocumentBlock("paragraph", " | ".join(self.row)))
            self.row = []
        elif tag in PARAGRAPH_TAGS:
            self.flush_paragraph()

    def text(self, value: str) -> None:
        if self.pre_depth:
            self.code.append(value)
        else:
            self.inline.append(value)

    def feed(self, event: Event) -> None:
        if event.kind == "start" and event.element is not None:
            self.start(event.element)
        elif event.kind == "end" and event.element is not None:
            self.end(event.element)
        else:
            self.text(event.text)

    def finish(self) -> list[DocumentBlock]:
        self.flush_paragraph()
        self.flush_items()
        return self.blocks


def build_blocks(root: Element, stats: TextStats) -> list[DocumentBlock]:
    def skip(element: Element) -> bool:
        if is_structurally_skipped(element):
            return True
        return has_boilerplate_label(element) and stats.text.get(element, 0) < stats.total * BOILERPLATE_TEXT_SHARE

    builder = BlockBuilder()
    for event in walk(root, skip):
        builder.feed(event)
    return builder.finish()


def find_body(root: Element) -> Element:
    for element in root.iter():
        if tag_of(element) == "body":
            return element
    return root


def find_title(root: Element, blocks: list[DocumentBlock]) -> str | None:
    for element in root.iter():
        if tag_of(element) == "title" and element.text:
            title = squash(element.text)[:MAX_TITLE_CHARACTERS]
            if title:
                return title
    for element in root.iter():
        if tag_of(element) == "meta" and element.attrib.get("property", "").lower() == "og:title":
            title = squash(element.attrib.get("content", ""))[:MAX_TITLE_CHARACTERS]
            if title:
                return title
    return next((block.text for block in blocks if block.kind == "heading" and block.level == 1), None)


def has_password_field(root: Element) -> bool:
    return any(
        tag_of(element) == "input" and element.attrib.get("type", "").strip().lower() == "password"
        for element in root.iter()
    )


def check_access(root: Element, title: str | None, blocks: list[DocumentBlock]) -> None:
    characters = sum(len(block.text) for block in blocks)
    sample = " ".join([title or "", *(block.text for block in blocks[:12])])[:2_000]
    if characters < LOGIN_FORM_CEILING and has_password_field(root):
        raise LoginWallDetected("password_form")
    if characters < LOGIN_PHRASE_CEILING and LOGIN_PHRASES.search(sample):
        raise LoginWallDetected("access_page")
    if characters < PAYWALL_CEILING and PAYWALL_PHRASES.search(" ".join(block.text for block in blocks)):
        raise LoginWallDetected("paywall")


def extract_html(markup: str, limits: ExtractionLimits) -> ExtractedDocument:
    guard_html(markup)
    root = parse_html(markup)
    body = find_body(root)
    stats = measure(body)
    content_root = pick_content_root(body, stats)
    blocks = build_blocks(content_root, stats)
    title = find_title(root, blocks)
    check_access(root, title, blocks)
    if sum(len(block.text) for block in blocks) < MIN_USEFUL_CHARACTERS:
        raise NoExtractableText("empty_page")
    fitted, truncated = fit_characters(blocks, limits.max_characters, truncate=limits.truncate_characters)
    return ExtractedDocument("html", title, fitted, truncated=truncated)
