import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from motionile.engine.ai.citations import prompt_json, without_sources_card
from motionile.engine.ai.formats.fields import FormatFieldsValue, fields_text
from motionile.engine.ai.formats.spec import FormatSpec
from motionile.engine.ai.graphs.deps import MS_PER_SECOND
from motionile.engine.ai.graphs.issues import issues_json
from motionile.engine.ai.job_options import AspectName, MediaOption
from motionile.engine.ai.ports import CompositionIssue, JobBrand, JobSnapshot
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.scenes.models import SceneModule
from motionile.engine.ai.storyboard import StoryboardIssue, StoryboardLimits, StoryboardScene
from motionile.engine.ai.storyboards import AnyStoryboard
from motionile.engine.audio.narration_models import NarrationDocument, NarrationScene
from motionile.engine.brand import BrandCopyRules
from motionile.engine.media import SceneAssetRef

AUDIENCE_LEVELS: Final = frozenset({"beginner", "intermediate", "advanced"})
SCENE_COUNT_BANDS: Final = ((20, (2, 3)), (40, (3, 5)), (75, (5, 8)))
LONGEST_SCENE_COUNT_RANGE: Final = (7, 12)
NONE_LABEL: Final = "none"
STORYBOARD_V3_LABEL: Final = "3"
RUNTIME_ONE_ONE: Final = "1.1"


def joined(lines: Iterable[str]) -> str:
    return "\n".join(lines)


def pairs_text(pairs: Iterable[tuple[str, str]]) -> str:
    return joined(f"{key}: {value}" for key, value in pairs)


YES_NO: Final = {True: "yes", False: "no"}


def scene_count_range(duration_seconds: int, limits: StoryboardLimits) -> tuple[int, int]:
    low, high = LONGEST_SCENE_COUNT_RANGE
    for ceiling, band in SCENE_COUNT_BANDS:
        if duration_seconds <= ceiling:
            low, high = band
            break
    return max(low, limits.min_scenes), min(high, limits.max_scenes)


def audience_level(job: JobSnapshot) -> str | None:
    depth = job.preferences.depth
    return depth if depth in AUDIENCE_LEVELS else None


def text_limits(aspects: Sequence[AspectName], limits: StoryboardLimits) -> str:
    return ", ".join(f"{aspect}={limits.on_screen_text_chars[aspect]}" for aspect in aspects)


@dataclass(frozen=True, slots=True)
class FormatPlan:
    spec: FormatSpec
    media_option: MediaOption
    max_media_requests: int
    brand_profile_id: str | None = None

    def pairs(self) -> list[tuple[str, str]]:
        spec = self.spec
        pairs = [("storyboardVersion", STORYBOARD_V3_LABEL), ("videoType", spec.slug)]
        if self.brand_profile_id is not None:
            pairs.append(("brandProfileId", self.brand_profile_id))
        pairs.extend(
            [
                ("promotional", YES_NO[spec.promotional]),
                ("mediaOption", self.media_option),
                ("maxMediaRequests", str(self.max_media_requests)),
                ("durationPresetsSeconds", ", ".join(str(value) for value in spec.duration_presets_s)),
                ("singleCallToAction", YES_NO[spec.single_cta]),
                ("numberedSteps", YES_NO[spec.numbered_steps]),
            ]
        )
        if spec.hook_window_ms is not None:
            pairs.append(("hookWindowSeconds", f"{spec.hook_window_ms / MS_PER_SECOND:.1f}"))
        return pairs


@dataclass(frozen=True, slots=True)
class PlanFlags:
    grounded: bool = False
    closing_card: bool = False
    format: FormatPlan | None = None


def plan_context(  # noqa: PLR0913, PLR0917
    job: JobSnapshot,
    visual_skills: Sequence[str],
    extra: str,
    limits: StoryboardLimits,
    scenes_to_change: Sequence[str],
    flags: PlanFlags | None = None,
    *,
    boundary: DataBoundary,
) -> str:
    options = job.options
    low, high = scene_count_range(options.duration_seconds, limits)
    pairs = [
        ("targetDurationSeconds", str(options.duration_seconds)),
        ("aspects", ", ".join(options.aspects)),
        ("language", options.language),
        ("styleSkill", options.style),
    ]
    level = audience_level(job)
    if level is not None:
        pairs.append(("audienceLevel", level))
    pairs.extend(
        [
            ("sceneCountRange", f"{low} to {high}"),
            ("wordsPerSecondRange", f"{limits.min_words_per_second:.1f} to {limits.max_words_per_second:.1f}"),
            ("onScreenTextLimits", text_limits(options.aspects, limits)),
            ("availableVisualSkills", ", ".join(visual_skills) or NONE_LABEL),
        ]
    )
    if scenes_to_change:
        pairs.append(("scenesToChange", ", ".join(scenes_to_change)))
    active = flags or PlanFlags()
    if active.format is not None:
        pairs.extend(active.format.pairs())
    elif active.grounded:
        pairs.append(("storyboardVersion", "2"))
    if active.closing_card:
        pairs.append(("closingScene", "a sources card is added after your last scene by the system; do not write one"))
    text = pairs_text(pairs)
    return delimit("context", f"{text}\n{extra}" if extra else text, boundary=boundary)


def format_fields_block(fields: FormatFieldsValue, boundary: DataBoundary) -> str:
    return delimit("format_fields", fields_text(fields), boundary=boundary)


def brand_text(rules: BrandCopyRules) -> str:
    lines = [f"tone: {rules.tone_preset}", f"language: {rules.language}"]
    if rules.tone_notes:
        lines.append(f"toneNotes: {rules.tone_notes}")
    if rules.niche:
        lines.append(f"niche: {rules.niche}")
    if rules.audience:
        lines.append(f"audience: {rules.audience}")
    if rules.banned_words:
        lines.append(f"bannedWords: {', '.join(rules.banned_words)}")
    if rules.end_card.enabled and rules.end_card.cta_text:
        lines.append(f"endCardCallToAction: {rules.end_card.cta_text}")
    return joined(lines)


def brand_block(brand: JobBrand, boundary: DataBoundary) -> str:
    return delimit("brand_profile", brand_text(brand.copy_rules), boundary=boundary)


def query_block(job: JobSnapshot, boundary: DataBoundary) -> str:
    return delimit("user_query", job.query or (job.topic.title if job.topic else ""), boundary=boundary)


def storyboard_block(storyboard: AnyStoryboard, boundary: DataBoundary) -> str:
    return delimit("previous_attempt", prompt_json(without_sources_card(storyboard)), boundary=boundary)


def instructions_block(instructions: str, boundary: DataBoundary) -> str:
    return delimit("revision_instructions", instructions, boundary=boundary)


def issues_block(issues: Iterable[CompositionIssue], boundary: DataBoundary) -> str:
    return delimit("issues", issues_json(issues), boundary=boundary)


def storyboard_issues_text(issues: Sequence[StoryboardIssue]) -> str:
    entries = [
        {
            key: value
            for key, value in {
                "code": issue.code.value,
                "sceneId": issue.scene_id,
                "message": issue.message,
                "details": issue.detail or None,
            }.items()
            if value is not None
        }
        for issue in issues
    ]
    return json.dumps(entries, ensure_ascii=False, separators=(",", ":"))


def storyboard_issues_block(issues: Sequence[StoryboardIssue], boundary: DataBoundary) -> str:
    return delimit("issues", storyboard_issues_text(issues), boundary=boundary)


@dataclass(frozen=True, slots=True)
class SceneBrief:
    scene: StoryboardScene
    scene_count: int
    aspects: Sequence[AspectName]
    style: str
    language: str
    duration_ms: int
    assets: tuple[SceneAssetRef, ...] = ()
    runtime_one_one: bool = False


def indented(prefix: str, values: Iterable[str]) -> list[str]:
    return [f"  {prefix}{value}" for value in values]


def scene_edit_lines(scene: StoryboardScene) -> list[str]:
    return [
        f"goal: {scene.goal}",
        f"visualBrief: {scene.visual_brief}",
        "layoutNotes:",
        *indented("", (f"{aspect}: {note}" for aspect, note in scene.layout_notes.items())),
        "onScreenText:",
        *indented("- ", scene.on_screen_text),
        f"keyTerms: {', '.join(scene.key_terms) or NONE_LABEL}",
    ]


def asset_line(asset: SceneAssetRef) -> str:
    return f"{asset.asset_id} {asset.kind} {asset.role}: {asset.alt_text}"


def runtime_lines(brief: SceneBrief) -> list[str]:
    if not brief.runtime_one_one:
        return []
    lines = [f"runtimeVersion: {RUNTIME_ONE_ONE}"]
    if brief.assets:
        lines.extend(["availableAssets (id kind role: alt text):", *indented("- ", map(asset_line, brief.assets))])
    else:
        lines.append(f"availableAssets: {NONE_LABEL}")
    return lines


def scene_context(brief: SceneBrief, boundary: DataBoundary, attempt: int | None = None) -> str:
    lines = [
        f"sceneId: {brief.scene.id}",
        f"position: {brief.scene.position}",
        f"sceneCount: {brief.scene_count}",
        f"aspects: {', '.join(brief.aspects)}",
        f"style: {brief.style}",
        f"durationSeconds: {brief.duration_ms / MS_PER_SECOND:.2f}",
        f"language: {brief.language}",
        *runtime_lines(brief),
    ]
    if attempt is not None:
        lines.append(f"attempt: {attempt}")
    return joined(
        [
            delimit("context", joined(lines), boundary=boundary),
            delimit("storyboard_edit", joined(scene_edit_lines(brief.scene)), boundary=boundary),
        ]
    )


def review_context(brief: SceneBrief, boundary: DataBoundary) -> str:
    scene = brief.scene
    lines = [f"sceneId: {scene.id}", f"style: {brief.style}", f"aspects: {', '.join(brief.aspects)}"]
    edited = [
        f"goal: {scene.goal}",
        "onScreenText:",
        *indented("- ", scene.on_screen_text),
        f"keyTerms: {', '.join(scene.key_terms) or NONE_LABEL}",
    ]
    return joined(
        [
            delimit("context", joined(lines), boundary=boundary),
            delimit("storyboard_edit", joined(edited), boundary=boundary),
        ]
    )


def scene_brief(
    storyboard: AnyStoryboard,
    narration: NarrationDocument,
    scene: StoryboardScene,
    *,
    assets: Sequence[SceneAssetRef] = (),
    runtime_one_one: bool = False,
) -> SceneBrief:
    return SceneBrief(
        scene=scene,
        scene_count=len(storyboard.scenes),
        aspects=storyboard.aspects,
        style=storyboard.style_skill,
        language=storyboard.language,
        duration_ms=narration_scene_of(narration, scene.id).duration_ms,
        assets=tuple(assets),
        runtime_one_one=runtime_one_one,
    )


def narration_scene_of(narration: NarrationDocument, scene_id: str) -> NarrationScene:
    return next(scene for scene in narration.scenes if scene.id == scene_id)


def narration_block(scene: NarrationScene, boundary: DataBoundary) -> str:
    words = [
        f"{word.index} {word.text} {word.scene_start_ms / MS_PER_SECOND:.2f} {word.scene_end_ms / MS_PER_SECOND:.2f}"
        for word in scene.words
    ]
    return delimit(
        "narration", "\n".join([scene.text, "words (index text startSeconds endSeconds):", *words]), boundary=boundary
    )


def module_block(module: SceneModule, boundary: DataBoundary) -> str:
    return delimit(
        "previous_attempt",
        module.model_dump_json(by_alias=True, include={"builder", "css", "assets"}),
        boundary=boundary,
    )


def module_text(module: SceneModule) -> str:
    return "\n".join([module.builder, module.css, *(asset.svg for asset in module.assets)])
