import re
from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from typing import Final

from motionile.engine.ai.articles.placeholder import VIDEO_PLACEHOLDER, VIDEO_PLACEHOLDER_HTML
from motionile.engine.ai.articles.sanitize import safe_url, sanitize_html

TAG_START: Final = re.compile(r"</?[A-Za-z]|<!--")
TAG_STOP: Final = re.compile(r"[>\n]")
COMMENT_END: Final = "-->"
MAX_ALT_CHARS: Final = 300
MAX_LINK_TEXT_CHARS: Final = 300
MAX_TARGET_CHARS: Final = 2_000
MAX_TITLE_CHARS: Final = 300
MAX_BOLD_CHARS: Final = 500
IMAGE: Final = re.compile(rf"!\[[^\]\n]{{0,{MAX_ALT_CHARS}}}\]\([^)\n]{{0,{MAX_TARGET_CHARS}}}\)")
LINK: Final = re.compile(
    rf"\[(?P<text>[^\]\n]{{1,{MAX_LINK_TEXT_CHARS}}})\]"
    rf"\((?P<target>(?:[^()\s]|\([^()\s]{{0,{MAX_TARGET_CHARS}}}\)){{1,{MAX_TARGET_CHARS}}})"
    rf"(?:\s{{1,10}}\"[^\"\n]{{0,{MAX_TITLE_CHARS}}}\")?\)"
)
SPACE_RUN: Final = re.compile(r"[ \t]{2,}")
CODE_SPAN: Final = re.compile(r"`([^`\n]+)`")
BOLD: Final = re.compile(rf"\*\*(?=\S)(.{{1,{MAX_BOLD_CHARS}}}?)(?<=\S)\*\*")
ITALIC: Final = re.compile(
    r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])|(?<![\w_])_(?=\S)([^_\n]+?)(?<=\S)_(?![\w_])"
)
HEADING: Final = re.compile(r"^(#{1,6})[ \t]+(.+)$")
FENCE: Final = re.compile(r"^(```|~~~)[ \t]*+([A-Za-z0-9+#-]{0,20})[ \t]*+$")
BULLET: Final = re.compile(r"^[ \t]{0,3}[-*+][ \t]+(.*)$")
ORDERED: Final = re.compile(r"^[ \t]{0,3}\d{1,3}[.)][ \t]+(.*)$")
QUOTE: Final = re.compile(r"^[ \t]{0,3}>[ \t]?(.*)$")
RULE: Final = re.compile(r"^[ \t]{0,3}([-*_])([ \t]*\1){2,}[ \t]*$")
SLOT: Final = re.compile(r"\x00(\d+)\x00")
CODE_LANGUAGE: Final = re.compile(r"^[a-z0-9+#-]{1,20}$")
HEADING_LEVELS: Final = {1: "h2", 2: "h2", 3: "h3", 4: "h4", 5: "h4", 6: "h4"}


def strip_markup(text: str) -> str:
    pieces: list[str] = []
    cursor = 0
    scan = 0
    stop = -1
    comments_left = True
    while (opening := TAG_START.search(text, scan)) is not None:
        start = opening.start()
        if opening.group() == "<!--":
            end = text.find(COMMENT_END, opening.end()) if comments_left else -1
            if end == -1:
                comments_left = False
                scan = start + 1
                continue
            finish = end + len(COMMENT_END)
        else:
            if stop < opening.end():
                found = TAG_STOP.search(text, opening.end())
                stop = found.start() if found else len(text)
            if stop >= len(text) or text[stop] != ">":
                scan = start + 1
                continue
            finish = stop + 1
        pieces.append(text[cursor:start])
        cursor = scan = finish
    pieces.append(text[cursor:])
    return "".join(pieces)


def keep_safe_links(text: str) -> str:
    without_images = IMAGE.sub("", text)

    def replace(match: re.Match[str]) -> str:
        if safe_url(match["target"]) is None:
            return match["text"]
        return match.group()

    return LINK.sub(replace, without_images)


def safe_markdown(text: str) -> tuple[str, bool]:
    stripped = keep_safe_links(strip_markup(text))
    if stripped == text:
        return text, False
    return SPACE_RUN.sub(" ", stripped), True


@dataclass(slots=True)
class InlineState:
    slots: list[str] = field(default_factory=list[str])

    def hold(self, html: str) -> str:
        self.slots.append(html)
        return f"\x00{len(self.slots) - 1}\x00"

    def restore(self, text: str) -> str:
        restored = text
        while SLOT.search(restored):
            restored = SLOT.sub(lambda match: self.slots[int(match.group(1))], restored)
        return restored


def render_inline(text: str) -> str:
    state = InlineState()
    held = CODE_SPAN.sub(
        lambda match: state.hold(f"<code>{escape(match.group(1), quote=False)}</code>"), text.replace("\x00", "")
    )

    def link(match: re.Match[str]) -> str:
        url = safe_url(match["target"])
        label = escape(match["text"], quote=False)
        if url is None:
            return label
        return state.hold(f'<a href="{escape(url, quote=True)}">{label}</a>')

    held = LINK.sub(link, held)
    escaped = escape(held, quote=False)
    emphasised = BOLD.sub(lambda match: f"<strong>{match.group(1)}</strong>", escaped)
    emphasised = ITALIC.sub(lambda match: f"<em>{match.group(1) or match.group(2)}</em>", emphasised)
    return state.restore(emphasised)


@dataclass(slots=True)
class BlockBuilder:
    parts: list[str] = field(default_factory=list[str])
    paragraph: list[str] = field(default_factory=list[str])
    items: list[str] = field(default_factory=list[str])
    quote: list[str] = field(default_factory=list[str])
    list_tag: str = ""
    placeholder_seen: bool = False

    def flush_paragraph(self) -> None:
        if self.paragraph:
            self.parts.append(f"<p>{render_inline(' '.join(self.paragraph))}</p>")
            self.paragraph = []

    def flush_list(self) -> None:
        if self.items:
            body = "".join(f"<li>{render_inline(item)}</li>" for item in self.items)
            self.parts.append(f"<{self.list_tag}>{body}</{self.list_tag}>")
            self.items = []
            self.list_tag = ""

    def flush_quote(self) -> None:
        if self.quote:
            self.parts.append(f"<blockquote><p>{render_inline(' '.join(self.quote))}</p></blockquote>")
            self.quote = []

    def flush(self) -> None:
        self.flush_paragraph()
        self.flush_list()
        self.flush_quote()

    def add_code(self, language: str, lines: list[str]) -> None:
        self.flush()
        body = escape("\n".join(lines), quote=False)
        attribute = f' class="language-{language}"' if CODE_LANGUAGE.match(language) else ""
        self.parts.append(f"<pre><code{attribute}>{body}</code></pre>")

    def add_item(self, tag: str, text: str) -> None:
        self.flush_paragraph()
        self.flush_quote()
        if self.list_tag and self.list_tag != tag:
            self.flush_list()
        self.list_tag = tag
        self.items.append(text)

    def add_placeholder(self) -> None:
        self.flush()
        if not self.placeholder_seen:
            self.parts.append(VIDEO_PLACEHOLDER_HTML)
            self.placeholder_seen = True


def read_fence(lines: list[str], start: int, language: str) -> tuple[str, list[str], int]:
    body: list[str] = []
    cursor = start + 1
    while cursor < len(lines) and not FENCE.match(lines[cursor]):
        body.append(lines[cursor])
        cursor += 1
    return language.lower(), body, cursor + 1


def classify_line(builder: BlockBuilder, line: str) -> None:
    handlers: tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], None]], ...] = (
        (HEADING, lambda match: add_heading(builder, match)),
        (BULLET, lambda match: builder.add_item("ul", match.group(1))),
        (ORDERED, lambda match: builder.add_item("ol", match.group(1))),
        (QUOTE, lambda match: add_quote(builder, match.group(1))),
    )
    for pattern, handle in handlers:
        match = pattern.match(line)
        if match is not None:
            handle(match)
            return
    builder.flush_list()
    builder.flush_quote()
    builder.paragraph.append(line.strip())


def heading_text(raw: str) -> str:
    trimmed = raw.rstrip(" 	").rstrip("#").rstrip(" 	")
    return trimmed or raw[:1]


def add_heading(builder: BlockBuilder, match: re.Match[str]) -> None:
    builder.flush()
    tag = HEADING_LEVELS[len(match.group(1))]
    builder.parts.append(f"<{tag}>{render_inline(heading_text(match.group(2)))}</{tag}>")


def add_quote(builder: BlockBuilder, text: str) -> None:
    builder.flush_paragraph()
    builder.flush_list()
    builder.quote.append(text.strip())


def render_blocks(markdown: str) -> str:
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    builder = BlockBuilder()
    cursor = 0
    while cursor < len(lines):
        line = lines[cursor]
        fence = FENCE.match(line)
        if fence is not None:
            language, body, cursor = read_fence(lines, cursor, fence.group(2))
            builder.add_code(language, body)
            continue
        cursor += 1
        if not line.strip():
            builder.flush()
        elif line.strip() == VIDEO_PLACEHOLDER:
            builder.add_placeholder()
        elif RULE.match(line):
            builder.flush()
            builder.parts.append("<hr>")
        else:
            classify_line(builder, line)
    builder.flush()
    return "".join(builder.parts)


def markdown_to_html(markdown: str) -> str:
    safe, _ = safe_markdown_keeping_fences(markdown)
    return sanitize_html(render_blocks(safe))


def safe_markdown_keeping_fences(markdown: str) -> tuple[str, bool]:
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    output: list[str] = []
    changed = False
    inside = False
    for line in lines:
        if FENCE.match(line):
            inside = not inside
            output.append(line)
        elif inside:
            output.append(line)
        else:
            cleaned, was_changed = safe_markdown(line)
            output.append(cleaned)
            changed = changed or was_changed
    return "\n".join(output), changed
