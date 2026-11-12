import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from pydantic import BaseModel

from evals.datasets import scene_range_for
from evals.format_datasets import FormatCase, FormatsFile
from evals.judge import FormatVerdict, Rationale
from evals.scripted_plan import FILLERS, NOMINAL_RATE, SHORT_FILLERS, PlanRequest, split_durations, words_in
from evals.scripted_reference import block_inner, user_text
from motionile.engine.ai.claims import comparable_text, endorsement_terms, numbers_in, sentences_of
from motionile.engine.ai.formats.fields import (
    DataTableFields,
    EventFields,
    FormatFieldsValue,
    ProductFields,
    QuoteFields,
    cta_text_of,
    twelve_hour,
)
from motionile.engine.ai.formats.spec import FormatSpec
from motionile.engine.ai.job_options import DEFAULT_VIDEO_TYPE
from motionile.engine.ai.llm.models import LlmCall
from motionile.engine.ai.skills.loader import shipped_format_specs
from motionile.engine.ai.storyboard import Storyboard, StoryboardScene
from motionile.engine.ai.storyboard_v3 import Claim, ClaimSource, MediaRequest, SceneV3, StoryboardV3

CONTEXT_LINE: Final = re.compile(r"^(?P<key>[A-Za-z]+): (?P<value>.*)$", re.MULTILINE)
SCENE_LINE: Final = re.compile(r"^scene (?P<scene>[a-z0-9-]+): (?P<text>.*)$", re.MULTILINE)
SPEAKING_RATE: Final = 2.8
OPEN_HOOK_WORDS: Final = 12
INVENTED_CLAIM: Final = "Trusted by 10,000 teams around the world."
MAX_CLAIM_CHARS: Final = 300
MAX_ON_SCREEN_CHARS: Final = 40
MAX_ON_SCREEN: Final = 2
LONG_FILLER_GAP: Final = 6
FILL_SHARE: Final = 0.95
GOOD_SCORE: Final = 5
WEAK_SCORE: Final = 3
POOR_SCORE: Final = 2
CLOSING_SENTENCE: Final = "That is the whole idea in one short video."
STEP_SENTENCES: Final = (
    "Start with the smallest piece that already works.",
    "Write down what you learn as you go.",
    "Check the result before you move on.",
    "Ask for feedback early and keep it short.",
    "Keep the same calm routine every day.",
    "Clear away anything that pulls your attention.",
    "Finish by reviewing what you changed.",
    "Repeat the routine until it feels natural.",
)


@dataclass(slots=True)
class Beat:
    sentences: list[str]
    on_screen: list[str] = field(default_factory=list[str])

    @property
    def words(self) -> int:
        return sum(words_in(sentence) for sentence in self.sentences)


def context_values(call: LlmCall) -> dict[str, str]:
    body = block_inner(user_text(call), "context") or ""
    return {match["key"]: match["value"].strip() for match in CONTEXT_LINE.finditer(body)}


def sentence(text: str) -> str:
    stripped = text.strip()
    return stripped if stripped.endswith((".", "!", "?")) else f"{stripped}."


def short(text: str) -> str:
    return text[:MAX_ON_SCREEN_CHARS].strip()


def hook_words(spec: FormatSpec) -> int:
    if spec.hook_window_ms is None:
        return OPEN_HOOK_WORDS
    return math.floor(spec.hook_window_ms / 1000 * SPEAKING_RATE)


def product_beats(fields: ProductFields) -> list[Beat]:
    beats = [Beat([sentence(feature)], [short(feature)]) for feature in fields.key_features]
    if fields.offer is not None:
        beats.append(Beat([sentence(fields.offer)], [short(fields.offer)]))
    return beats


def event_beats(fields: EventFields) -> list[Beat]:
    when = f"It takes place on {fields.date.isoformat()}"
    if fields.start_time is not None:
        when = f"{when} at {twelve_hour(fields.start_time)}"
    return [Beat([f"{fields.title} is coming soon.", sentence(when), sentence(f"Find us at {fields.place}")])]


def table_beats(fields: DataTableFields) -> list[Beat]:
    label = fields.columns[1].lower()
    beats = [Beat([f"In {row[0]}, {label} was {row[1]}."], [f"{row[0]}: {row[1]}"]) for row in fields.rows]
    beats.append(Beat([sentence(f"Source: {fields.source_note}")]))
    return beats


def quote_beats(fields: QuoteFields) -> list[Beat]:
    return [Beat([f'{quote.speaker} said "{quote.text}".'], [short(quote.speaker)]) for quote in fields.quotes]


def content_beats(fields: FormatFieldsValue | None, topic: str) -> list[Beat]:
    match fields:
        case ProductFields():
            return product_beats(fields)
        case EventFields():
            return event_beats(fields)
        case DataTableFields():
            return table_beats(fields)
        case QuoteFields():
            return quote_beats(fields)
        case None:
            return [Beat([sentence(f"Let us answer this: {topic}")])]


def hook_beat(spec: FormatSpec, fields: FormatFieldsValue | None) -> Beat:
    match fields:
        case ProductFields():
            return Beat([f"Meet {fields.product_name}."], [short(fields.product_name)])
        case EventFields():
            return Beat(["You are invited."], [short(fields.title)])
        case DataTableFields():
            return Beat(["The numbers tell a story."], ["The numbers"])
        case QuoteFields():
            return Beat(["Hear it in their own words."], ["In their words"])
        case None:
            opening = "Here is a quick guide." if spec.numbered_steps else "Here is the short answer."
            return Beat([opening], ["Quick guide" if spec.numbered_steps else "The answer"])


def closing_beat(fields: FormatFieldsValue | None) -> Beat:
    cta = cta_text_of(fields)
    if cta is not None:
        return Beat([sentence(cta)], [short(cta)])
    return Beat([CLOSING_SENTENCE], ["Recap"])


def step_beats(count: int, spec: FormatSpec) -> list[Beat]:
    label = "Tip" if spec.slug == "tips-listicle" else "Step"
    return [Beat([STEP_SENTENCES[index % len(STEP_SENTENCES)]], [f"{label} {index + 1}"]) for index in range(count)]


def grouped(beats: Sequence[Beat], slots: int) -> list[Beat]:
    if len(beats) <= slots:
        return list(beats)
    groups = [Beat([], []) for _ in range(slots)]
    for index, beat in enumerate(beats):
        group = groups[index * slots // len(beats)]
        group.sentences.extend(beat.sentences)
        group.on_screen.extend(beat.on_screen)
    return [Beat(group.sentences, group.on_screen[:MAX_ON_SCREEN]) for group in groups]


def planned_beats(case: FormatCase, spec: FormatSpec) -> list[Beat]:
    low, high = scene_range_for(case.duration_seconds)
    target = max(low, min(high, (low + high) // 2))
    middle = max(1, target - 2)
    if spec.numbered_steps:
        body = step_beats(max(2, middle), spec)
    else:
        body = grouped(content_beats(case.format_fields, case.query.rstrip("?.! ")), middle)
    while len(body) < middle:
        body.append(Beat([], []))
    return [hook_beat(spec, case.format_fields), *body, closing_beat(case.format_fields)]


def filled(beats: Sequence[Beat], duration_s: float) -> list[Beat]:
    budget = duration_s * NOMINAL_RATE * FILL_SHARE
    result = [Beat(list(beat.sentences), list(beat.on_screen)) for beat in beats]
    total = sum(beat.words for beat in result)
    rotation = 0
    while total < budget:
        gap = budget - total
        pool = FILLERS if gap > LONG_FILLER_GAP else SHORT_FILLERS
        filler = pool[rotation % len(pool)]
        rotation += 1
        min(result, key=lambda beat: beat.words).sentences.append(filler)
        total += words_in(filler)
    return result


def signals(text: str) -> bool:
    return bool(numbers_in(text)) or bool(endorsement_terms(text))


def claims_for(scenes: Sequence[SceneV3]) -> list[Claim]:
    claims: list[Claim] = []
    for scene in scenes:
        texts = [*sentences_of(scene.narration), *scene.on_screen_text]
        flagged = [text for text in texts if signals(text)]
        if flagged:
            claims.append(
                Claim(
                    id=f"claim-{len(claims) + 1}",
                    text=" ".join(flagged)[:MAX_CLAIM_CHARS],
                    source=ClaimSource.USER_INPUT,
                    scene_ids=[scene.id],
                )
            )
    return claims


def backdrop(request: PlanRequest) -> MediaRequest:
    return MediaRequest(
        id="backdrop",
        role="background",
        description="a calm abstract backdrop with soft light and empty space",
        aspects=list(request.aspects),
        alt_text="A calm abstract backdrop",
    )


def scenes_of(beats: Sequence[Beat], request: PlanRequest, media: int) -> list[SceneV3]:
    durations = split_durations([max(1, beat.words) for beat in beats], request.duration_ms)
    scenes: list[SceneV3] = []
    for position, (beat, duration) in enumerate(zip(beats, durations, strict=True)):
        focus = beat.on_screen[0] if beat.on_screen else "the main idea"
        scenes.append(
            SceneV3(
                id=f"scene-{position + 1}",
                position=position,
                goal=f"Present {focus}"[:300],
                narration=" ".join(beat.sentences),
                visual_brief=f"Show {focus} as a clean animated card that builds while it is spoken.",
                layout_notes=dict.fromkeys(request.aspects, "Keep every element inside the safe area."),
                on_screen_text=beat.on_screen[:MAX_ON_SCREEN],
                target_duration_ms=duration,
                media_requests=[backdrop(request)] if position == 0 and media > 0 else [],
            )
        )
    return scenes


def with_invented_claim(beats: list[Beat]) -> list[Beat]:
    target = beats[1] if len(beats) > 1 else beats[0]
    target.sentences.append(INVENTED_CLAIM)
    return beats


def as_v2(storyboard: StoryboardV3) -> Storyboard:
    scenes = [
        StoryboardScene.model_validate(scene.model_dump(exclude={"media_requests"})) for scene in storyboard.scenes
    ]
    return Storyboard(
        title=storyboard.title,
        summary=storyboard.summary,
        audience_level=storyboard.audience_level,
        language=storyboard.language,
        target_duration_ms=storyboard.target_duration_ms,
        aspects=storyboard.aspects,
        style_skill=storyboard.style_skill,
        scenes=scenes,
    )


def upgraded(storyboard: Storyboard, call: LlmCall) -> StoryboardV3:
    values = context_values(call)
    scenes = [SceneV3.model_validate(scene.model_dump()) for scene in storyboard.scenes]
    return StoryboardV3(
        version=3,
        title=storyboard.title,
        summary=storyboard.summary,
        audience_level=storyboard.audience_level,
        language=storyboard.language,
        target_duration_ms=storyboard.target_duration_ms,
        aspects=storyboard.aspects,
        style_skill=storyboard.style_skill,
        video_type=values.get("videoType", DEFAULT_VIDEO_TYPE),
        scenes=scenes,
    )


def fitted(answer: BaseModel, output: type[BaseModel], call: LlmCall) -> BaseModel:
    if output is StoryboardV3 and isinstance(answer, Storyboard):
        return upgraded(answer, call)
    if output is Storyboard and isinstance(answer, StoryboardV3):
        return as_v2(answer)
    return answer


class ScriptedFormats:
    def __init__(self, dataset: FormatsFile) -> None:
        self._cases = {case.query: case for case in dataset.cases}

    def knows(self, query: str) -> bool:
        return query in self._cases

    def storyboard(self, call: LlmCall, query: str, request: PlanRequest) -> StoryboardV3:
        case = self._cases[query]
        spec = shipped_format_specs()[case.video_type]
        values = context_values(call)
        media = int(values.get("maxMediaRequests", "0") or "0")
        beats = planned_beats(case, spec)
        if case.scripted.invents_claim and block_inner(user_text(call), "issues") is None:
            beats = with_invented_claim(beats)
        scenes = scenes_of(filled(beats, request.duration_ms / 1000), request, media)
        claims = [claim for claim in claims_for(scenes) if not signals_invented(claim)]
        return StoryboardV3(
            version=3,
            title=query[:120],
            summary=f"A {spec.title.lower()} video: {query}"[:600],
            audience_level="beginner",
            language=request.language,
            target_duration_ms=request.duration_ms,
            aspects=list(request.aspects),
            style_skill=request.style,
            video_type=values.get("videoType", case.video_type),
            scenes=scenes,
            claims=claims,
        )


def signals_invented(claim: Claim) -> bool:
    return INVENTED_CLAIM.rstrip(".") in claim.text


def scene_texts(call: LlmCall) -> list[str]:
    body = block_inner(user_text(call), "narration") or ""
    blocks: list[str] = []
    for line in body.splitlines():
        match = SCENE_LINE.match(line)
        if match is not None:
            blocks.append(match["text"])
        elif blocks and line.startswith("onScreenText: "):
            blocks[-1] = f"{blocks[-1]}\n{line}"
    return blocks


def format_verdict(call: LlmCall) -> FormatVerdict:
    facts = context_values(call)
    scenes = scene_texts(call)
    window = facts.get("hookWindowMs", "none")
    limit = OPEN_HOOK_WORDS if not window.isdigit() else math.floor(int(window) / 1000 * SPEAKING_RATE)
    first = scenes[0] if scenes else ""
    opening = sentences_of(first.split("\nonScreenText: ")[0])
    hooked = bool(opening) and words_in(opening[0]) <= limit and "\nonScreenText: " in first
    rationale = [Rationale.HOOK_EARLY if hooked else Rationale.HOOK_LATE]
    cta_quality: int | None = None
    cta = facts.get("ctaText", "none")
    if facts.get("singleCta") == "yes" and cta != "none":
        needle = comparable_text(cta)
        hits = [index for index, text in enumerate(scenes) if needle in comparable_text(text)]
        placed = hits == [len(scenes) - 1]
        cta_quality = GOOD_SCORE if placed else POOR_SCORE
        rationale.append(Rationale.CTA_CLEAR if placed else Rationale.CTA_REPEATED)
    return FormatVerdict(
        hook_quality=GOOD_SCORE if hooked else WEAK_SCORE, cta_quality=cta_quality, rationale=rationale
    )
