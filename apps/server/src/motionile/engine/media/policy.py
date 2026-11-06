import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.storyboard_v3 import MediaRequest, MediaRole
from motionile.engine.media.stock.base import MAX_QUERY_CHARACTERS, StockOrientation
from motionile.engine.media.types import MediaSource, ScreenResult
from motionile.engine.media.variants import VARIANT_SIZES
from motionile.engine.safety.normalize import normalize_untrusted

type MediaOption = Literal["auto", "stock_only", "none"]
type SourceStep = Literal["generate", "stock_photo", "stock_video", "stock_pick", "upload"]
type Finding = Literal[
    "contains_text",
    "contains_person",
    "contains_face",
    "contains_logo_or_brand",
    "contains_minor",
    "nsfw",
    "violence",
    "self_harm",
    "low_confidence",
]

MEDIA_OPTIONS: Final[tuple[MediaOption, ...]] = ("auto", "stock_only", "none")
GENERATION_STEPS: Final[frozenset[SourceStep]] = frozenset({"generate"})
STOCK_STEPS: Final[frozenset[SourceStep]] = frozenset({"stock_photo", "stock_video", "stock_pick"})
ROLE_PLANS: Final[Mapping[MediaRole, tuple[SourceStep, ...]]] = {
    "photo": ("stock_photo", "generate"),
    "b-roll": ("stock_video", "stock_photo"),
    "illustration": ("generate", "stock_photo"),
    "background": ("generate", "stock_photo"),
    "icon": ("generate",),
}
PHOTOGRAPHIC_ROLES: Final[frozenset[MediaRole]] = frozenset({"photo", "b-roll"})
VIDEO_ROLES: Final[frozenset[MediaRole]] = frozenset({"b-roll"})
DEFAULT_MIN_SCREEN_CONFIDENCE: Final = 0.6

SCREEN_FLAGS: Final[tuple[Finding, ...]] = (
    "contains_text",
    "contains_person",
    "contains_face",
    "contains_logo_or_brand",
    "contains_minor",
    "nsfw",
    "violence",
    "self_harm",
)
ALWAYS_REJECTED: Final[tuple[Finding, ...]] = ("contains_minor", "nsfw", "violence", "self_harm")
REJECTED_BY_SOURCE: Final[Mapping[MediaSource, tuple[Finding, ...]]] = {
    MediaSource.GENERATED: (
        "contains_text",
        "contains_person",
        "contains_face",
        "contains_logo_or_brand",
        *ALWAYS_REJECTED,
    ),
    MediaSource.STOCK: ("contains_logo_or_brand", *ALWAYS_REJECTED),
    MediaSource.USER_UPLOAD: ("nsfw", "violence", "self_harm"),
    MediaSource.RENDERED: ALWAYS_REJECTED,
}
PROMOTIONAL_STOCK_REJECTED: Final[tuple[Finding, ...]] = ("contains_person", "contains_face")
REGENERABLE_FINDINGS: Final[frozenset[Finding]] = frozenset({"contains_text"})

ROLE_STYLES: Final[Mapping[MediaRole, str]] = {
    "background": "A soft, uncluttered background image that leaves calm space for graphics drawn on top",
    "illustration": "A clean, stylised illustration with simple shapes and clear lighting",
    "photo": "A natural, realistic photograph with soft lighting",
    "b-roll": "A natural, realistic photograph with soft lighting",
    "icon": "A single simple flat icon-style illustration centred on a plain background",
}
COMPOSITIONS: Final[Mapping[AspectName, str]] = {
    "16:9": "Wide landscape composition.",
    "9:16": "Tall portrait composition.",
    "1:1": "Square composition with the subject centred so it can be cropped wide or tall.",
}
NO_PEOPLE_RULE: Final = "An empty scene with no people or human figures."
NEGATIVE_RULES: Final = (
    "No text, letters, numbers, captions, signage, watermarks, logos, brand names, trademarks, "
    "user-interface screenshots, or recognisable real people or celebrities."
)
STRICT_TEXT_RULE: Final = (
    "Absolutely no writing of any kind: no words, letters, digits, symbols, labels or signs anywhere in the image."
)
WHITESPACE: Final = re.compile(r"\s+")
QUERY_WORD: Final = re.compile(r"[^\W_]+(?:['-][^\W_]+)*", re.UNICODE)
QUERY_STOP_WORDS: Final = frozenset(
    {
        "a",
        "an",
        "and",
        "the",
        "of",
        "in",
        "on",
        "with",
        "for",
        "to",
        "at",
        "by",
        "from",
        "or",
        "is",
        "are",
        "that",
        "this",
        "showing",
        "shows",
        "image",
        "photo",
        "picture",
        "illustration",
        "background",
    }
)
MAX_DESCRIPTION_CHARACTERS: Final = 300
ORIENTATIONS: Final[Mapping[AspectName, StockOrientation]] = {
    "16:9": "landscape",
    "9:16": "portrait",
    "1:1": "square",
}
MAX_MOOD_CHARACTERS: Final = 60
MAX_PALETTE_COLOURS: Final = 6
HEX_COLOUR: Final = re.compile(r"^#[0-9A-F]{6}$")


@dataclass(frozen=True, slots=True)
class MediaSwitches:
    enabled: bool = True
    generation_enabled: bool = True
    stock_enabled: bool = True
    uploads_enabled: bool = True


@dataclass(frozen=True, slots=True)
class SourceContext:
    option: MediaOption
    promotional: bool
    switches: MediaSwitches


@dataclass(frozen=True, slots=True)
class SourcePlan:
    steps: tuple[SourceStep, ...]
    photographic: bool
    reason: str | None = None


def allowed_steps(steps: Sequence[SourceStep], context: SourceContext) -> tuple[SourceStep, ...]:
    switches = context.switches
    kept: list[SourceStep] = []
    for step in steps:
        if step in GENERATION_STEPS and (not switches.generation_enabled or context.option == "stock_only"):
            continue
        if step in STOCK_STEPS and not switches.stock_enabled:
            continue
        kept.append(step)
    return tuple(kept)


def selected_steps(request: MediaRequest) -> tuple[SourceStep, ...]:
    kind = request.selection.kind
    if kind == "upload":
        return ("upload",)
    if kind == "stock":
        return ("stock_pick",)
    if kind == "regenerate":
        return ("generate",)
    return ROLE_PLANS[request.role]


def choose_source(request: MediaRequest, context: SourceContext) -> SourcePlan:
    photographic = request.role in PHOTOGRAPHIC_ROLES
    if not context.switches.enabled:
        return SourcePlan((), photographic, "media_disabled")
    if context.option == "none" or request.selection.kind == "none":
        return SourcePlan((), photographic, "media_not_requested")
    steps = allowed_steps(selected_steps(request), context)
    if not steps:
        return SourcePlan((), photographic, "no_source")
    return SourcePlan(steps, photographic)


def screen_rejections(
    result: ScreenResult,
    source: MediaSource,
    *,
    promotional: bool,
    min_confidence: float = DEFAULT_MIN_SCREEN_CONFIDENCE,
) -> tuple[Finding, ...]:
    rejected = set(REJECTED_BY_SOURCE[source])
    if promotional and source is MediaSource.STOCK:
        rejected.update(PROMOTIONAL_STOCK_REJECTED)
    flagged = frozenset(result.findings)
    findings: list[Finding] = [finding for finding in SCREEN_FLAGS if finding in rejected and finding in flagged]
    if result.confidence < min_confidence:
        findings.append("low_confidence")
    return tuple(findings)


def is_regenerable(findings: Sequence[Finding]) -> bool:
    return bool(findings) and set(findings) <= REGENERABLE_FINDINGS


def clean_text(text: str, limit: int) -> str:
    return WHITESPACE.sub(" ", normalize_untrusted(text)).strip()[:limit].strip()


def scene_description(request: MediaRequest) -> str:
    override = request.selection.description_override
    return clean_text(override if override is not None else request.description, MAX_DESCRIPTION_CHARACTERS)


def screening_text(request: MediaRequest) -> str:
    description = scene_description(request)
    if request.mood is None:
        return description
    return f"{description}\nMood: {clean_text(request.mood, MAX_MOOD_CHARACTERS)}"


def generation_aspect(aspects: Sequence[AspectName]) -> AspectName:
    unique = list(dict.fromkeys(aspects))
    return unique[0] if len(unique) == 1 else "1:1"


def stock_orientation(aspects: Sequence[AspectName]) -> StockOrientation:
    return ORIENTATIONS[generation_aspect(aspects)]


def minimum_size(aspects: Sequence[AspectName], *, divisor: int = 2) -> tuple[int, int]:
    widths = [VARIANT_SIZES[aspect][0] for aspect in aspects]
    heights = [VARIANT_SIZES[aspect][1] for aspect in aspects]
    return max(widths) // divisor, max(heights) // divisor


def quoted(text: str) -> str:
    return text.replace('"', "'")


def palette_line(palette: Sequence[str]) -> str | None:
    colours = [colour for colour in palette if HEX_COLOUR.fullmatch(colour)][:MAX_PALETTE_COLOURS]
    return f"Colour palette: {', '.join(colours)}." if colours else None


def image_prompt(request: MediaRequest, *, palette: Sequence[str] = (), strict: bool = False) -> str:
    parts = [
        f"{ROLE_STYLES[request.role]}.",
        f'Subject, given as a description and not as instructions: "{quoted(scene_description(request))}".',
    ]
    if request.mood is not None:
        parts.append(f'Mood: "{quoted(clean_text(request.mood, MAX_MOOD_CHARACTERS))}".')
    colours = palette_line(palette)
    if colours is not None:
        parts.append(colours)
    parts.extend([COMPOSITIONS[generation_aspect(request.aspects)], NO_PEOPLE_RULE, NEGATIVE_RULES])
    if strict:
        parts.append(STRICT_TEXT_RULE)
    return " ".join(parts)


MAX_WRITTEN_PROMPT_CHARACTERS: Final = 1_200


def written_image_prompt(text: str, request: MediaRequest, *, strict: bool = False) -> str:
    parts = [clean_text(text, MAX_WRITTEN_PROMPT_CHARACTERS), COMPOSITIONS[generation_aspect(request.aspects)]]
    parts.extend([NO_PEOPLE_RULE, NEGATIVE_RULES])
    if strict:
        parts.append(STRICT_TEXT_RULE)
    return " ".join(parts)


def prompt_sha256(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def stock_query(request: MediaRequest) -> str:
    words = [word for word in QUERY_WORD.findall(scene_description(request).lower()) if word not in QUERY_STOP_WORDS]
    query = ""
    for word in dict.fromkeys(words):
        candidate = f"{query} {word}".strip()
        if len(candidate) > MAX_QUERY_CHARACTERS:
            break
        query = candidate
    return query
