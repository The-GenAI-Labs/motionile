import html
from collections.abc import Mapping
from typing import Final
from urllib.parse import urlsplit

from pydantic import JsonValue

from motionile.engine.ai.articles import has_video_placeholder, remove_video_placeholder, replace_video_placeholder
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.providers.article_content import (
    EmbedStyle,
    youtube_embed_url,
    youtube_video_id,
    youtube_watch_url,
)

MARKDOWN_KEY: Final = "markdown"
HTML_KEY: Final = "html"
EMBED_STYLE_SETTING: Final = "embed_style"
LINK_BY_DEFAULT: Final = frozenset({Platform.HASHNODE})
LINK_LABEL: Final = "Watch the video"
IFRAME_PLATFORMS: Final = frozenset({Platform.BLOGGER, Platform.GHOST})


def usable(url: str | None) -> str | None:
    if url is None:
        return None
    parts = urlsplit(url)
    return url if parts.scheme == "https" and parts.hostname and not parts.username and not parts.password else None


def uses_native_embed(platform: Platform, settings: Mapping[str, JsonValue]) -> bool:
    style = settings.get(EMBED_STYLE_SETTING)
    if platform in LINK_BY_DEFAULT:
        return style == EmbedStyle.NATIVE.value
    return style != EmbedStyle.LINK.value


def markdown_link(url: str) -> str:
    return f"[{LINK_LABEL}]({url.replace('(', '%28').replace(')', '%29')})"


def markdown_embed(platform: Platform, url: str, native: bool) -> str:
    video_id = youtube_video_id(url) if native else None
    if video_id is not None and platform is Platform.DEVTO:
        return f"{{% embed {youtube_watch_url(video_id)} %}}"
    if video_id is not None and platform is Platform.HASHNODE:
        return f"%[{youtube_watch_url(video_id)}]"
    return markdown_link(url)


def html_embed(platform: Platform, url: str, native: bool) -> str:
    video_id = youtube_video_id(url) if native else None
    if video_id is not None and platform in IFRAME_PLATFORMS:
        source = html.escape(youtube_embed_url(video_id), quote=True)
        frame = (
            f'<iframe width="560" height="315" src="{source}" title="{LINK_LABEL}" '
            'frameborder="0" allowfullscreen></iframe>'
        )
        if platform is Platform.GHOST:
            return f'<figure class="kg-card kg-embed-card">{frame}</figure>'
        return frame
    if video_id is not None and platform is Platform.WORDPRESS:
        watch = html.escape(youtube_watch_url(video_id), quote=True)
        return (
            '<figure class="wp-block-embed is-type-video is-provider-youtube wp-block-embed-youtube">'
            f'<div class="wp-block-embed__wrapper">\n{watch}\n</div></figure>'
        )
    escaped = html.escape(url, quote=True)
    return f'<p><a href="{escaped}">{LINK_LABEL}</a></p>'


def place_video(
    article: Mapping[str, JsonValue], platform: Platform, url: str | None, settings: Mapping[str, JsonValue]
) -> tuple[dict[str, JsonValue], bool]:
    result = dict(article)
    safe = usable(url)
    native = uses_native_embed(platform, settings)
    placed = False
    for key, render in ((MARKDOWN_KEY, markdown_embed), (HTML_KEY, html_embed)):
        body = result.get(key)
        if not isinstance(body, str) or not has_video_placeholder(body):
            continue
        placed = True
        result[key] = (
            remove_video_placeholder(body)
            if safe is None
            else replace_video_placeholder(body, render(platform, safe, native))
        )
    return result, placed
