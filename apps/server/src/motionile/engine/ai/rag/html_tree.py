import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Final, Literal, NamedTuple, Protocol, cast
from xml.etree.ElementTree import Element

import html5lib

type EventKind = Literal["start", "end", "text"]
type Skip = Callable[[Element], bool]

ALWAYS_SKIPPED: Final = frozenset(
    {
        "head",
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "math",
        "canvas",
        "iframe",
        "object",
        "embed",
        "nav",
        "footer",
        "aside",
        "input",
        "button",
        "select",
        "textarea",
        "dialog",
        "audio",
        "video",
        "picture",
        "map",
        "img",
        "link",
        "meta",
        "title",
    }
)
HIDDEN_STYLE: Final = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:\.0+)?(?:px|pt|em|rem|%)?\s*(?:;|$)"
    r"|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$)|text-indent\s*:\s*-\d{3,}|(?:left|top)\s*:\s*-\d{4,}"
    r"|color\s*:\s*transparent|clip\s*:\s*rect\(\s*0",
    re.IGNORECASE,
)
BOILERPLATE_WORDS: Final = frozenset(
    {
        "sidebar",
        "advert",
        "advertisement",
        "banner",
        "cookie",
        "cookies",
        "consent",
        "gdpr",
        "popup",
        "modal",
        "newsletter",
        "subscribe",
        "share",
        "sharing",
        "social",
        "breadcrumb",
        "breadcrumbs",
        "related",
        "recommended",
        "promo",
        "toolbar",
        "navbar",
        "navigation",
        "footer",
        "masthead",
        "comments",
        "skip",
    }
)
AD_CLASSES: Final = frozenset({"ad", "ads", "adsbygoogle", "adslot"})
WORD_SPLIT: Final = re.compile(r"[\s_-]+")
BOILERPLATE_TEXT_SHARE: Final = 0.4


class Event(NamedTuple):
    kind: EventKind
    element: Element | None
    text: str


@dataclass(slots=True)
class TextStats:
    text: dict[Element, int] = field(default_factory=dict[Element, int])
    links: dict[Element, int] = field(default_factory=dict[Element, int])
    parents: dict[Element, Element] = field(default_factory=dict[Element, Element])
    total: int = 0


class TreeParser(Protocol):
    def parse(self, stream: str) -> Element: ...


def parse_html(markup: str) -> Element:
    parser = cast("TreeParser", html5lib.HTMLParser(namespaceHTMLElements=False))
    return parser.parse(markup)


def tag_of(element: Element) -> str:
    tag = cast("object", element.tag)
    return tag.lower() if isinstance(tag, str) and "{" not in tag else ""


def is_hidden(element: Element) -> bool:
    attributes = element.attrib
    if "hidden" in attributes or attributes.get("aria-hidden", "").strip().lower() == "true":
        return True
    if attributes.get("type", "").strip().lower() == "hidden":
        return True
    return HIDDEN_STYLE.search(attributes.get("style", "")) is not None


def is_structurally_skipped(element: Element) -> bool:
    tag = tag_of(element)
    return not tag or tag in ALWAYS_SKIPPED or is_hidden(element)


def has_boilerplate_label(element: Element) -> bool:
    classes = element.attrib.get("class", "")
    identifier = element.attrib.get("id", "")
    if AD_CLASSES.intersection(classes.lower().split()):
        return True
    return bool(BOILERPLATE_WORDS.intersection(WORD_SPLIT.split(f"{classes} {identifier}".lower())))


def walk(root: Element, skip: Skip) -> Iterator[Event]:
    if skip(root):
        return
    yield Event("start", root, "")
    if root.text:
        yield Event("text", None, root.text)
    stack: list[tuple[Element, Iterator[Element]]] = [(root, iter(root))]
    while stack:
        parent, children = stack[-1]
        child = next(children, None)
        if child is None:
            stack.pop()
            yield Event("end", parent, "")
            if stack and parent.tail:
                yield Event("text", None, parent.tail)
            continue
        if skip(child):
            if child.tail:
                yield Event("text", None, child.tail)
            continue
        yield Event("start", child, "")
        if child.text:
            yield Event("text", None, child.text)
        stack.append((child, iter(child)))


def measure(root: Element) -> TextStats:
    stats = TextStats()
    open_elements: list[Element] = []
    link_depth = 0
    for event in walk(root, is_structurally_skipped):
        if event.kind == "start" and event.element is not None:
            if open_elements:
                stats.parents[event.element] = open_elements[-1]
            open_elements.append(event.element)
            stats.text[event.element] = 0
            stats.links[event.element] = 0
            link_depth += tag_of(event.element) == "a"
        elif event.kind == "text" and open_elements:
            length = len(event.text.strip())
            stats.text[open_elements[-1]] += length
            if link_depth:
                stats.links[open_elements[-1]] += length
        elif event.kind == "end" and event.element is not None:
            finished = open_elements.pop()
            link_depth -= tag_of(finished) == "a"
            if open_elements:
                stats.text[open_elements[-1]] += stats.text[finished]
                stats.links[open_elements[-1]] += stats.links[finished]
    stats.total = stats.text.get(root, 0)
    return stats
