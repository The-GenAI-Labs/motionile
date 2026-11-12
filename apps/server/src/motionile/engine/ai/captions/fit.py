import re
from dataclasses import dataclass
from typing import Final

from motionile.engine.ai.captions.brand import (
    banned_found,
    banned_words_of,
    brand_hashtags,
    first_clean,
    without_banned,
    without_banned_words,
)
from motionile.engine.ai.captions.chapters import build_chapters, render_chapters
from motionile.engine.ai.captions.models import (
    Adjustment,
    CaptionDraft,
    CaptionIssue,
    CaptionLimits,
    CaptionOutput,
    IssueCode,
)
from motionile.engine.ai.captions.profiles import PlatformProfile
from motionile.engine.ai.claims import drop_sentences_with, duration_numbers, unsupported_numbers
from motionile.engine.ai.fitting import (
    clean_hashtags,
    compose_text,
    single_line,
    strip_characters,
    trim_to_limit,
)
from motionile.engine.ai.material import PostMaterial
from motionile.engine.brand import BrandCopyRules
from motionile.engine.brand.banned_words import contains_banned

LINKS: Final = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
BLANK_RUNS: Final = re.compile(r"\n{3,}")
SPACE_RUNS: Final = re.compile(r"[ \t]{2,}")
LINE_ENDINGS: Final = re.compile(r"\r\n?")
TRAILING_SPACES: Final = re.compile(r"[ \t]+\n")


@dataclass(frozen=True, slots=True)
class FitContext:
    material: PostMaterial
    limits: CaptionLimits
    profile: PlatformProfile
    brand: BrandCopyRules | None = None

    @property
    def banned_words(self) -> tuple[str, ...]:
        return banned_words_of(self.brand)


@dataclass(frozen=True, slots=True)
class FitResult:
    draft: CaptionDraft
    issues: tuple[CaptionIssue, ...]


def clean_body(text: str, forbidden: str) -> str:
    unified = LINE_ENDINGS.sub("\n", strip_characters(text, forbidden))
    spaced = SPACE_RUNS.sub(" ", TRAILING_SPACES.sub("\n", unified))
    return BLANK_RUNS.sub("\n\n", spaced).strip()


def allowed_numbers(material: PostMaterial) -> set[str]:
    return duration_numbers(material.total_seconds) | {str(len(material.spoken_scenes))}


def fallback_caption(material: PostMaterial) -> str:
    return material.summary


def fit_title(
    raw: str | None, context: FitContext, issues: list[CaptionIssue], adjustments: list[Adjustment]
) -> str | None:
    limits = context.limits
    maximum = limits.title_max
    if maximum is None:
        return None
    title = single_line(strip_characters(raw or "", context.profile.forbidden_characters))
    if not title:
        issues.append(CaptionIssue(IssueCode.MISSING_TITLE))
        title = single_line(context.material.title)
    length = limits.count(title)
    if length > maximum:
        issues.append(CaptionIssue(IssueCode.TITLE_TOO_LONG, f"{length} counted, limit {maximum}"))
        adjustments.append(Adjustment.TITLE_TRIMMED)
        title = trim_to_limit(title, limits.count, maximum)
    return title


def remove_unsupported(
    title: str | None,
    body: str,
    context: FitContext,
    issues: list[CaptionIssue],
    adjustments: list[Adjustment],
) -> tuple[str | None, str]:
    material = context.material
    spoken = f"{title or ''}\n{body}"
    found = unsupported_numbers(spoken, material.corpus, allowed_numbers(material))
    if not found:
        return title, body
    issues.append(CaptionIssue(IssueCode.UNSUPPORTED_NUMBER, ", ".join(found)))
    adjustments.append(Adjustment.CLAIMS_REMOVED)
    if title is not None and unsupported_numbers(title, material.corpus, allowed_numbers(material)):
        title = trim_to_limit(single_line(material.title), context.limits.count, context.limits.title_max or 0)
    stripped = drop_sentences_with(body, found)
    if not stripped:
        adjustments.append(Adjustment.CAPTION_REPLACED)
        stripped = fallback_caption(material)
    return title, stripped


def remove_banned(  # noqa: PLR0913, PLR0917
    output: CaptionOutput,
    title: str | None,
    body: str,
    context: FitContext,
    issues: list[CaptionIssue],
    adjustments: list[Adjustment],
) -> tuple[str | None, str]:
    words = context.banned_words
    chapter_titles = [chapter.title for chapter in output.chapters]
    found = banned_found([title or "", body, *output.hashtags, *chapter_titles], words)
    if not found:
        return title, body
    issues.append(CaptionIssue(IssueCode.BANNED_WORD, ", ".join(found)))
    adjustments.append(Adjustment.BANNED_WORDS_REMOVED)
    if title is not None and contains_banned(title, words):
        replacement = first_clean([single_line(context.material.title)], words)
        title = replacement or without_banned_words(title, words)
        maximum = context.limits.title_max or 0
        title = trim_to_limit(title, context.limits.count, maximum) if title else title
    cleaned = without_banned(body, words)
    if not cleaned:
        adjustments.append(Adjustment.CAPTION_REPLACED)
        cleaned = without_banned(fallback_caption(context.material), words)
    return title, cleaned


def fit_hashtags(raw: list[str], context: FitContext, adjustments: list[Adjustment]) -> list[str]:
    merged = brand_hashtags(raw, context.brand) if context.brand is not None else raw
    cleaned = clean_hashtags(merged)
    if len(cleaned) < len(merged):
        adjustments.append(Adjustment.HASHTAGS_CLEANED)
    cap = context.limits.hashtag_cap
    if len(cleaned) > cap:
        adjustments.append(Adjustment.HASHTAGS_TRIMMED)
        return cleaned[:cap]
    return cleaned


def chapter_block(output: CaptionOutput, context: FitContext, adjustments: list[Adjustment]) -> str:
    if not context.profile.chapters:
        return ""
    words = context.banned_words
    titles = {
        chapter.scene_id: chapter.title for chapter in output.chapters if not contains_banned(chapter.title, words)
    }
    block = render_chapters(build_chapters(context.material.scenes, titles))
    adjustments.append(Adjustment.CHAPTERS_ADDED if block else Adjustment.CHAPTERS_OMITTED)
    return block


def with_chapters(body: str, chapters: str) -> str:
    if not chapters:
        return body
    return f"{body}\n\n{chapters}" if body else chapters


def fit_length(  # noqa: PLR0913, PLR0917
    body: str,
    chapters: str,
    hashtags: list[str],
    context: FitContext,
    issues: list[CaptionIssue],
    adjustments: list[Adjustment],
) -> tuple[str, str, list[str]]:
    limits = context.limits
    inline = context.profile.inline_hashtags

    def composed(text: str, tags: list[str], block: str) -> str:
        return compose_text(with_chapters(text, block), tags, inline=inline)

    kept = list(hashtags)
    bare = limits.count(composed(body, [], chapters))
    if bare > limits.caption_max:
        issues.append(CaptionIssue(IssueCode.CAPTION_TOO_LONG, f"{bare} counted, limit {limits.caption_max}"))
        if kept:
            adjustments.append(Adjustment.HASHTAGS_TRIMMED)
            kept = []
        if limits.count(composed("", [], chapters)) > limits.caption_max:
            adjustments.append(Adjustment.CHAPTERS_OMITTED)
            chapters = ""
        adjustments.append(Adjustment.CAPTION_TRIMMED)
        body = trim_to_limit(body, lambda text: limits.count(composed(text, [], chapters)), limits.caption_max)
        return body, chapters, kept
    dropped = False
    while kept and limits.count(composed(body, kept, chapters)) > limits.caption_max:
        kept.pop()
        dropped = True
    if dropped:
        adjustments.append(Adjustment.HASHTAGS_TRIMMED)
    return body, chapters, kept


def fit_output(output: CaptionOutput, context: FitContext) -> FitResult:
    issues: list[CaptionIssue] = []
    adjustments: list[Adjustment] = []
    title = fit_title(output.title, context, issues, adjustments)
    body = clean_body(output.caption, context.profile.forbidden_characters)
    if not body:
        adjustments.append(Adjustment.CAPTION_REPLACED)
        body = fallback_caption(context.material)
    unlinked = clean_body(LINKS.sub("", body), context.profile.forbidden_characters)
    if unlinked != body:
        adjustments.append(Adjustment.LINKS_REMOVED)
        body = unlinked or fallback_caption(context.material)
    title, body = remove_unsupported(title, body, context, issues, adjustments)
    title, body = remove_banned(output, title, body, context, issues, adjustments)
    hashtags = fit_hashtags(output.hashtags, context, adjustments)
    chapters = chapter_block(output, context, adjustments)
    body, chapters, hashtags = fit_length(body, chapters, hashtags, context, issues, adjustments)
    caption = with_chapters(body, chapters)
    text = compose_text(caption, hashtags, inline=context.profile.inline_hashtags)
    draft = CaptionDraft(
        platform=context.limits.platform,
        title=title,
        caption=caption,
        hashtags=hashtags,
        text=text,
        length=context.limits.count(text),
        limit=context.limits.caption_max,
        adjustments=list(dict.fromkeys(adjustments)),
    )
    return FitResult(draft, tuple(issues))
