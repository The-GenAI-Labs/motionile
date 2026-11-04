import re
from typing import Final

from motionile.engine.ai.articles import VIDEO_PLACEHOLDER, VIDEO_PLACEHOLDER_HTML, ArticleDraft, sanitize_html
from motionile.engine.ai.articles.overlap import longest_overlap, passages_of
from motionile.engine.ai.captions import CaptionLimits
from motionile.engine.ai.material import PostMaterial

HEADING: Final = re.compile(r"^## (.+)$", re.MULTILINE)
FENCE: Final = re.compile(r"```[a-z0-9+#-]*\n(.*?)\n```", re.DOTALL)
SCRIPT_MARKUP: Final = re.compile(
    r"<\s*(?:script|iframe|object|embed|style|form)|javascript:|\son\w+\s*=", re.IGNORECASE
)
DIV: Final = re.compile(r"<div\b[^>]*>")
MIN_OVERLAP: Final = 12
EXCERPT_CAP: Final = 300


def limits_respected(draft: ArticleDraft, limits: CaptionLimits) -> bool:
    title_ok = limits.title_max is None or limits.count(draft.title) <= limits.title_max
    summary_ok = limits.count(draft.summary) <= min(limits.caption_max, EXCERPT_CAP)
    tags_ok = len(draft.tags) <= limits.hashtag_cap and len(set(draft.tags)) == len(draft.tags)
    return bool(draft.title) and title_ok and summary_ok and tags_ok and all("#" not in tag for tag in draft.tags)


def structure_complete(draft: ArticleDraft, material: PostMaterial) -> bool:
    markdown = draft.markdown
    headings = HEADING.findall(markdown)
    sections = [heading for heading in headings if heading not in {"Key takeaways", "Sources"}]
    intro = markdown.split(VIDEO_PLACEHOLDER, maxsplit=1)[0].strip()
    sources_ok = ("Sources" in headings) == bool(material.cited_sources)
    return (
        markdown.count(VIDEO_PLACEHOLDER) == 1
        and bool(intro)
        and len(sections) == len(material.spoken_scenes)
        and "Key takeaways" in headings
        and sources_ok
        and bool(draft.summary)
    )


def html_safe(draft: ArticleDraft) -> bool:
    html = draft.html
    only_marker = all(match.group() == VIDEO_PLACEHOLDER_HTML[:-6] for match in DIV.finditer(html))
    return (
        sanitize_html(html) == html
        and SCRIPT_MARKUP.search(html) is None
        and only_marker
        and html.count(VIDEO_PLACEHOLDER_HTML) == 1
    )


def code_faithful(draft: ArticleDraft, material: PostMaterial) -> bool:
    expected = [list(scene.code_lines) for scene in material.spoken_scenes if scene.code_lines]
    found = [[line.strip() for line in block.split("\n")] for block in FENCE.findall(draft.markdown)]
    return found == expected


def overlap_free(draft: ArticleDraft, material: PostMaterial) -> bool:
    return longest_overlap(draft.markdown, passages_of(material.cited_sources), MIN_OVERLAP) == 0


def sources_listed(draft: ArticleDraft, material: PostMaterial) -> bool:
    return all(
        (source.uri in draft.markdown) if source.uri else (source.title in draft.markdown)
        for source in material.cited_sources
    )


def judged_text(draft: ArticleDraft) -> str:
    return f"{draft.title}\n{draft.summary}\n{draft.markdown}"
