import re
from html import escape
from typing import Final, Protocol, cast
from urllib.parse import urlsplit
from xml.etree.ElementTree import Element

import html5lib

from motionile.engine.ai.articles.placeholder import VIDEO_ATTRIBUTE, VIDEO_ATTRIBUTE_VALUE, VIDEO_PLACEHOLDER_HTML

ALLOWED_TAGS: Final = frozenset(
    {"p", "h2", "h3", "h4", "ul", "ol", "li", "strong", "em", "code", "pre", "blockquote", "a", "hr", "br", "div"}
)
VOID_TAGS: Final = frozenset({"hr", "br"})
DROPPED_WITH_CONTENT: Final = frozenset(
    {
        "script",
        "style",
        "iframe",
        "frame",
        "frameset",
        "object",
        "embed",
        "applet",
        "noscript",
        "template",
        "svg",
        "math",
        "form",
        "input",
        "button",
        "select",
        "textarea",
        "title",
        "head",
        "meta",
        "link",
        "base",
        "audio",
        "video",
        "source",
        "track",
        "canvas",
        "img",
        "picture",
    }
)
HEADING_SHIFT: Final = {"h1": "h2", "h2": "h2", "h3": "h3", "h4": "h4", "h5": "h4", "h6": "h4"}
SAFE_SCHEMES: Final = frozenset({"http", "https", "mailto"})
LANGUAGE_CLASS: Final = re.compile(r"^language-[a-z0-9+#-]{1,20}$")
CONTROL_CHARACTERS: Final = re.compile(
    r"[\x00-\x20\x7f-\x9f\N{ZERO WIDTH SPACE}-\N{RIGHT-TO-LEFT MARK}"
    r"\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}\N{ZERO WIDTH NO-BREAK SPACE}]+"
)
MAX_HREF_CHARS: Final = 2_000
LINK_REL: Final = "noopener noreferrer nofollow"


class FragmentParser(Protocol):
    def parseFragment(self, stream: str) -> Element: ...  # noqa: N802


def parse_fragment(markup: str) -> Element:
    parser = cast("FragmentParser", html5lib.HTMLParser(namespaceHTMLElements=False))
    return parser.parseFragment(markup)


def tag_name(element: Element) -> str:
    tag = cast("object", element.tag)
    return tag.lower() if isinstance(tag, str) and "{" not in tag else ""


def safe_url(raw: str) -> str | None:
    candidate = CONTROL_CHARACTERS.sub("", raw)
    if not candidate or len(candidate) > MAX_HREF_CHARS:
        return None
    parts = urlsplit(candidate)
    if parts.scheme.lower() not in SAFE_SCHEMES:
        return None
    if parts.scheme.lower() in {"http", "https"} and not parts.netloc:
        return None
    return candidate


def is_video_placeholder(element: Element) -> bool:
    return dict(element.attrib) == {VIDEO_ATTRIBUTE: VIDEO_ATTRIBUTE_VALUE} and len(element) == 0


def attributes_of(tag: str, element: Element) -> str:
    if tag == "a":
        href = safe_url(element.attrib.get("href", ""))
        if href is None:
            return ""
        return f' href="{escape(href, quote=True)}" rel="{LINK_REL}"'
    if tag == "code":
        language = element.attrib.get("class", "")
        return f' class="{language}"' if LANGUAGE_CLASS.match(language) else ""
    return ""


def render_children(element: Element) -> str:
    parts = [escape(element.text or "", quote=False)]
    for child in element:
        parts.append(render_element(child))
        parts.append(escape(child.tail or "", quote=False))
    return "".join(parts)


def render_element(element: Element) -> str:
    tag = HEADING_SHIFT.get(tag_name(element), tag_name(element))
    if not tag or tag in DROPPED_WITH_CONTENT:
        return ""
    if tag == "div":
        return VIDEO_PLACEHOLDER_HTML if is_video_placeholder(element) else render_children(element)
    if tag not in ALLOWED_TAGS:
        return render_children(element)
    if tag == "a" and not attributes_of(tag, element):
        return render_children(element)
    if tag in VOID_TAGS:
        return f"<{tag}>"
    return f"<{tag}{attributes_of(tag, element)}>{render_children(element)}</{tag}>"


def sanitize_html(markup: str) -> str:
    root = parse_fragment(markup)
    return render_children(root).strip()
