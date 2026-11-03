import re
from dataclasses import dataclass
from typing import Final

from motionile.engine.ai.articles.markdown import markdown_to_html, safe_markdown_keeping_fences, strip_markup
from motionile.engine.ai.articles.models import (
    DEFAULT_CODE_LANGUAGE,
    EXCERPT_CAP,
    MAX_CODE_LANGUAGE_CHARS,
    MAX_TAKEAWAYS,
    ArticleAdjustment,
    ArticleDraft,
    ArticleIssue,
    ArticleIssueCode,
    ArticleOutput,
    ArticleSectionOutput,
)
from motionile.engine.ai.articles.overlap import longest_overlap, passages_of, remove_overlapping_sentences
from motionile.engine.ai.articles.placeholder import VIDEO_PLACEHOLDER
from motionile.engine.ai.articles.sanitize import safe_url
from motionile.engine.ai.captions.models import CaptionLimits
from motionile.engine.ai.claims import drop_sentences_with, duration_numbers, unsupported_numbers
from motionile.engine.ai.fitting import clean_hashtags, single_line, trim_to_limit
from motionile.engine.ai.material import PostMaterial, SceneMaterial
from motionile.engine.ai.rag.overlap import SourcePassage

HEADING_CHARS: Final = 80
LANGUAGE_PATTERN: Final = re.compile(r"^[a-z0-9+#-]+$")
WORDS: Final = re.compile(r"\w+", re.UNICODE)
LINK_SPECIALS: Final = str.maketrans({"[": "(", "]": ")"})
PLACEHOLDER_ONLY: Final = re.compile(re.escape(VIDEO_PLACEHOLDER))


@dataclass(frozen=True, slots=True)
class ArticleContext:
    material: PostMaterial
    limits: CaptionLimits
    platform: str


@dataclass(frozen=True, slots=True)
class BuiltSection:
    scene_id: str
    heading: str
    body: str
    code: str
    language: str


@dataclass(frozen=True, slots=True)
class AssembledArticle:
    draft: ArticleDraft
    issues: tuple[ArticleIssue, ...]


@dataclass(slots=True)
class Tracker:
    issues: list[ArticleIssue]
    adjustments: list[ArticleAdjustment]
    unsupported: set[str]

    def note(self, adjustment: ArticleAdjustment) -> None:
        if adjustment not in self.adjustments:
            self.adjustments.append(adjustment)


def clean_markdown(text: str, tracker: Tracker) -> str:
    cleaned, changed = safe_markdown_keeping_fences(text.strip())
    if changed:
        tracker.note(ArticleAdjustment.MARKUP_REMOVED)
    return cleaned.replace(VIDEO_PLACEHOLDER, "").strip()


def heading_for(scene: SceneMaterial) -> str:
    return trim_to_limit(single_line(scene.goal), len, HEADING_CHARS)


def language_of(raw: str | None) -> str:
    candidate = (raw or "").strip().lower()
    if candidate and len(candidate) <= MAX_CODE_LANGUAGE_CHARS and LANGUAGE_PATTERN.match(candidate):
        return candidate
    return DEFAULT_CODE_LANGUAGE


def code_of(scene: SceneMaterial, written: ArticleSectionOutput | None) -> str:
    shown = list(scene.code_lines)
    if not shown:
        return ""
    proposed = written.code if written is not None and written.code else ""
    lines = [line.rstrip() for line in proposed.replace("\r\n", "\n").split("\n") if line.strip()]
    if [line.strip() for line in lines] == shown:
        return "\n".join(lines)
    return "\n".join(shown)


def scrub(text: str, passages: list[SourcePassage], tracker: Tracker) -> str:
    result = text
    if tracker.unsupported:
        reduced = drop_sentences_with(result, tracker.unsupported)
        if reduced != result:
            tracker.note(ArticleAdjustment.CLAIMS_REMOVED)
        result = reduced
    if passages and longest_overlap(result, passages):
        tracker.note(ArticleAdjustment.SOURCE_TEXT_REMOVED)
        result = remove_overlapping_sentences(result, passages)
    return result


def check_overlap(label: str, text: str, passages: list[SourcePassage], tracker: Tracker) -> None:
    run = longest_overlap(text, passages) if passages else 0
    if run:
        tracker.issues.append(ArticleIssue(ArticleIssueCode.SOURCE_OVERLAP, f"{label} repeats {run} consecutive words"))


def built_section(
    scene: SceneMaterial, written: ArticleSectionOutput | None, context: ArticleContext, tracker: Tracker
) -> BuiltSection | None:
    passages = passages_of(context.material.sources_of(scene))
    if written is None:
        tracker.note(ArticleAdjustment.SECTIONS_FILLED)
        heading, body, language = heading_for(scene), scene.narration, DEFAULT_CODE_LANGUAGE
    else:
        heading = single_line(strip_markup(written.heading)) or heading_for(scene)
        body, language = clean_markdown(written.body, tracker), language_of(written.code_language)
        check_overlap(scene.scene_id, body, passages, tracker)
    body = scrub(body, passages, tracker)
    if not body and written is not None:
        body = scrub(scene.narration, passages, tracker)
    if not body and not scene.code_lines:
        tracker.note(ArticleAdjustment.SECTIONS_DROPPED)
        return None
    return BuiltSection(scene.scene_id, heading, body, code_of(scene, written), language)


def fit_title(raw: str, context: ArticleContext, tracker: Tracker) -> str:
    limits = context.limits
    title = single_line(strip_markup(raw))
    if not title:
        tracker.issues.append(ArticleIssue(ArticleIssueCode.MISSING_TITLE))
        title = single_line(context.material.title)
    maximum = limits.title_max
    if maximum is not None and limits.count(title) > maximum:
        tracker.issues.append(
            ArticleIssue(ArticleIssueCode.TITLE_TOO_LONG, f"{limits.count(title)} counted, limit {maximum}")
        )
        tracker.note(ArticleAdjustment.TITLE_TRIMMED)
        title = trim_to_limit(title, limits.count, maximum)
    return title


def fit_excerpt(raw: str, context: ArticleContext, tracker: Tracker) -> str:
    limits = context.limits
    maximum = min(limits.caption_max, EXCERPT_CAP)
    excerpt = scrub(single_line(strip_markup(raw)), [], tracker) or single_line(context.material.summary)
    if limits.count(excerpt) > maximum:
        tracker.issues.append(
            ArticleIssue(ArticleIssueCode.EXCERPT_TOO_LONG, f"{limits.count(excerpt)} counted, limit {maximum}")
        )
        tracker.note(ArticleAdjustment.EXCERPT_TRIMMED)
        excerpt = trim_to_limit(excerpt, limits.count, maximum)
    return excerpt


def fit_tags(raw: list[str], context: ArticleContext, tracker: Tracker) -> list[str]:
    cleaned = [tag.casefold().replace("_", "") for tag in clean_hashtags(raw)]
    cleaned = list(dict.fromkeys(tag for tag in cleaned if tag))
    if len(cleaned) < len(raw):
        tracker.note(ArticleAdjustment.TAGS_CLEANED)
    cap = context.limits.hashtag_cap
    if len(cleaned) > cap:
        tracker.note(ArticleAdjustment.TAGS_TRIMMED)
        return cleaned[:cap]
    return cleaned


def fit_takeaways(
    raw: list[str], context: ArticleContext, tracker: Tracker, passages: list[SourcePassage]
) -> list[str]:
    cleaned = [scrub(single_line(strip_markup(item)), passages, tracker) for item in raw]
    kept = list(dict.fromkeys(item for item in cleaned if item))[:MAX_TAKEAWAYS]
    if kept:
        return kept
    tracker.note(ArticleAdjustment.TAKEAWAYS_FILLED)
    goals = [single_line(scene.goal) for scene in context.material.spoken_scenes]
    return goals[:3]


def escape_label(text: str) -> str:
    return single_line(strip_markup(text)).translate(LINK_SPECIALS)


def link_target(url: str) -> str:
    return url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def sources_section(material: PostMaterial) -> str:
    seen: set[str] = set()
    lines: list[str] = []
    for source in material.cited_sources:
        key = source.uri or source.title
        if key in seen:
            continue
        seen.add(key)
        label = escape_label(source.title) or "Source"
        link = safe_url(source.uri) if source.uri else None
        lines.append(f"- [{label}]({link_target(link)})" if link else f"- {label}")
    return "\n".join(lines)


def section_markdown(section: BuiltSection) -> str:
    parts = [f"## {section.heading}"]
    if section.body:
        parts.append(section.body)
    if section.code:
        parts.append(f"```{section.language}\n{section.code}\n```")
    return "\n\n".join(parts)


def compose_markdown(intro: str, sections: list[BuiltSection], takeaways: list[str], sources: str) -> str:
    parts = [intro, VIDEO_PLACEHOLDER, *(section_markdown(section) for section in sections)]
    parts.append("## Key takeaways\n\n" + "\n".join(f"- {item}" for item in takeaways))
    if sources:
        parts.append("## Sources\n\n" + sources)
    return "\n\n".join(part for part in parts if part) + "\n"


def written_texts(output: ArticleOutput) -> list[str]:
    return [
        output.title,
        output.excerpt,
        output.intro,
        *(section.body for section in output.sections),
        *output.takeaways,
    ]


def find_unsupported(output: ArticleOutput, material: PostMaterial, tracker: Tracker) -> None:
    allowed = duration_numbers(material.total_seconds) | {str(len(material.spoken_scenes))}
    found: set[str] = set()
    for text in written_texts(output):
        found.update(unsupported_numbers(text, material.corpus, allowed))
    if found:
        tracker.unsupported = found
        tracker.issues.append(ArticleIssue(ArticleIssueCode.UNSUPPORTED_NUMBER, ", ".join(sorted(found))))


def report_unknown_scenes(output: ArticleOutput, material: PostMaterial, tracker: Tracker) -> None:
    known = {scene.scene_id for scene in material.spoken_scenes}
    for section in output.sections:
        if section.scene_id not in known:
            tracker.issues.append(ArticleIssue(ArticleIssueCode.UNKNOWN_SCENE, section.scene_id))


def word_count(markdown: str) -> int:
    return len(WORDS.findall(PLACEHOLDER_ONLY.sub("", markdown)))


def assemble_article(output: ArticleOutput, context: ArticleContext) -> AssembledArticle:
    material = context.material
    tracker = Tracker([], [], set())
    report_unknown_scenes(output, material, tracker)
    find_unsupported(output, material, tracker)
    passages = passages_of(material.cited_sources)
    title = scrub(fit_title(output.title, context, tracker), [], tracker) or single_line(material.title)
    excerpt = fit_excerpt(output.excerpt, context, tracker)
    intro_raw = clean_markdown(output.intro, tracker)
    check_overlap("intro", intro_raw, passages, tracker)
    intro = scrub(intro_raw, passages, tracker) or single_line(material.summary)
    written: dict[str, ArticleSectionOutput] = {}
    for section in output.sections:
        written.setdefault(section.scene_id, section)
    built = [
        section
        for scene in material.spoken_scenes
        if (section := built_section(scene, written.get(scene.scene_id), context, tracker)) is not None
    ]
    takeaways = fit_takeaways(output.takeaways, context, tracker, passages)
    markdown = compose_markdown(intro, built, takeaways, sources_section(material))
    draft = ArticleDraft(
        platform=context.platform,
        title=title,
        summary=excerpt,
        tags=fit_tags(output.tags, context, tracker),
        markdown=markdown,
        html=markdown_to_html(markdown),
        word_count=word_count(markdown),
        adjustments=tracker.adjustments,
    )
    return AssembledArticle(draft, tuple(tracker.issues))
