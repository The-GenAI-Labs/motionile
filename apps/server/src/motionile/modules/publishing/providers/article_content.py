import html
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from urllib.parse import parse_qs, urlsplit

from pydantic import JsonValue

from motionile.modules.publishing.providers.base import MediaSource, PublishRequest
from motionile.modules.publishing.providers.json_payload import get_str, invalid_article

MAX_URL_CHARS = 2048
MAX_TITLE_CHARS = 300
MAX_TAG_CHARS = 100
YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"})
YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_PATH_PREFIXES = ("/embed/", "/shorts/", "/live/")
IMAGE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
PUBLISHED_STATUS = "published"
DRAFT_STATUS = "draft"
STATUS_SETTING = "status"
EMBED_STYLE_SETTING = "embed_style"
DISCLOSURE_LINE_SETTING = "ai_disclosure_line"


class SignedFetcher(Protocol):
    async def __call__(self, url: str, max_bytes: int) -> bytes | None: ...


class EmbedStyle(StrEnum):
    NATIVE = "native"
    LINK = "link"


@dataclass(frozen=True, slots=True)
class ArticleContent:
    title: str
    markdown: str | None
    html: str | None
    summary: str | None
    tags: tuple[str, ...]
    cover_url: str | None
    canonical_url: str | None
    embed_url: str | None
    publish: bool
    embed_style: EmbedStyle

    def require_markdown(self) -> str:
        if not self.markdown:
            raise invalid_article("The article has no Markdown body.")
        return self.markdown

    def require_html(self) -> str:
        if not self.html:
            raise invalid_article("The article has no HTML body.")
        return self.html


def disclosure_line_of(settings: Mapping[str, JsonValue]) -> str | None:
    line = settings.get(DISCLOSURE_LINE_SETTING)
    if not isinstance(line, str):
        return None
    return " ".join(line.split()) or None


def caption_with_disclosure(caption: str | None, settings: Mapping[str, JsonValue]) -> str | None:
    line = disclosure_line_of(settings)
    if line is None:
        return caption
    text = (caption or "").strip()
    return f"{text}\n\n{line}" if text else line


def with_markdown_line(markdown: str | None, line: str | None) -> str | None:
    if markdown is None or line is None:
        return markdown
    return f"{markdown.rstrip()}\n\n*{line}*"


def with_html_line(markup: str | None, line: str | None) -> str | None:
    if markup is None or line is None:
        return markup
    return f"{markup.rstrip()}\n<p><em>{html.escape(line)}</em></p>"


def article_from(request: PublishRequest, *, default_style: EmbedStyle = EmbedStyle.NATIVE) -> ArticleContent:
    article = request.article or {}
    title = " ".join((request.title or get_str(article, "title") or "").split())
    if not title:
        raise invalid_article("The article has no title.")
    if len(title) > MAX_TITLE_CHARS:
        raise invalid_article("The article title is too long.")
    status = request.settings.get(STATUS_SETTING, DRAFT_STATUS)
    if status not in {DRAFT_STATUS, PUBLISHED_STATUS}:
        raise invalid_article("The article status must be draft or published.")
    style = request.settings.get(EMBED_STYLE_SETTING, default_style.value)
    if style not in {item.value for item in EmbedStyle}:
        raise invalid_article("The embed style must be native or link.")
    line = disclosure_line_of(request.settings)
    return ArticleContent(
        title=title,
        markdown=with_markdown_line(get_str(article, "markdown"), line),
        html=with_html_line(get_str(article, "html"), line),
        summary=get_str(article, "summary"),
        tags=clean_tags(request.hashtags),
        cover_url=https_url(get_str(article, "coverImageUrl"), "cover image"),
        canonical_url=https_url(request.canonical_url, "canonical"),
        embed_url=https_url(request.embed_url, "video"),
        publish=status == PUBLISHED_STATUS,
        embed_style=EmbedStyle(str(style)),
    )


def clean_tags(values: tuple[str, ...]) -> tuple[str, ...]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for value in values:
        tag = " ".join(value.lstrip("#").split())[:MAX_TAG_CHARS]
        if tag and tag.casefold() not in seen:
            seen.add(tag.casefold())
            cleaned.append(tag)
    return tuple(cleaned)


def https_url(value: str | None, label: str) -> str | None:
    if value is None:
        return None
    candidate = value.strip()
    parts = urlsplit(candidate)
    valid = (
        0 < len(candidate) <= MAX_URL_CHARS
        and parts.scheme == "https"
        and bool(parts.hostname)
        and not parts.username
        and not any(character.isspace() or ord(character) < ord(" ") for character in candidate)
    )
    if not valid:
        raise invalid_article(f"The {label} address must be an https URL.")
    return candidate


def youtube_video_id(url: str) -> str | None:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        return None
    candidate: str | None = None
    if host == "youtu.be":
        candidate = parts.path.lstrip("/").split("/")[0]
    elif parts.path == "/watch":
        values = parse_qs(parts.query).get("v", [])
        candidate = values[0] if values else None
    else:
        for prefix in YOUTUBE_PATH_PREFIXES:
            if parts.path.startswith(prefix):
                candidate = parts.path.removeprefix(prefix).split("/")[0]
    return candidate if candidate is not None and YOUTUBE_ID.fullmatch(candidate) else None


def youtube_watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def youtube_embed_url(video_id: str) -> str:
    return f"https://www.youtube-nocookie.com/embed/{video_id}"


def truncate_words(text: str, limit: int) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    clipped = collapsed[:limit]
    boundary = clipped.rfind(" ")
    return (clipped[:boundary] if boundary > limit // 2 else clipped).rstrip(" ,;:-")


def image_extension(source: MediaSource) -> str | None:
    return IMAGE_TYPES.get(source.content_type.lower())


async def read_image(source: MediaSource, max_bytes: int, fetch_signed: SignedFetcher) -> bytes | None:
    if source.size_bytes > max_bytes:
        return None
    if source.stream is not None:
        collected = bytearray()
        async for chunk in source.stream.open(0):
            collected.extend(chunk)
            if len(collected) > max_bytes:
                return None
        return bytes(collected)
    if source.signed_url is not None:
        return await fetch_signed(source.signed_url, max_bytes)
    return None
