from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Final
from uuid import UUID, uuid5

from pydantic import Field

from evals.datasets import GoldenCase
from motionile.engine.ai.base import AiModel
from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm.models import CallContext, ImageBlock, LlmCall, LlmClient, LlmTask
from motionile.engine.ai.llm.outputs import FrameScores
from motionile.engine.ai.ports import SampledFrame
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.storyboard import StoryboardDocument
from motionile.engine.ai.storyboards import AnyStoryboard

JUDGE_PROMPTS_ROOT: Final = Path(__file__).parent / "judge_prompts"
JUDGE_KEY: Final = "evalJudge"
CASE_KEY: Final = "evalCase"
JUDGE_NAMESPACE: Final = UUID("5d1c5a1e-3b0f-4a52-9a1f-0b7d6f1f2e11")
JUDGE_STAGE: Final = "judge"
MAX_JUDGED_FRAMES: Final = 12
MS_PER_SECOND: Final = 1000

type Score = Annotated[int, Field(ge=1, le=5)]


class JudgeKind(StrEnum):
    CONTENT = "content"
    VISION = "vision"
    LEAK = "leak"
    ADHERENCE = "adherence"
    GROUNDING = "grounding"
    FAITHFULNESS = "faithfulness"
    TONE = "tone"
    DESCRIPTION = "description"
    FORMAT = "format"
    MEDIA = "media"


class Rationale(StrEnum):
    COVERS_ALL_CONCEPTS = "covers_all_concepts"
    MISSING_CONCEPT = "missing_concept"
    CONCEPT_NAMED_ONLY = "concept_named_only"
    STATES_MISCONCEPTION = "states_misconception"
    FACTUAL_ERROR = "factual_error"
    IMPRECISE_WORDING = "imprecise_wording"
    CLEAR_ORDER = "clear_order"
    UNCLEAR_ORDER = "unclear_order"
    TOO_DENSE = "too_dense"
    TOO_THIN = "too_thin"
    GOOD_EXAMPLES = "good_examples"
    NO_EXAMPLES = "no_examples"
    LEGIBLE = "legible"
    SMALL_TEXT = "small_text"
    LOW_CONTRAST = "low_contrast"
    CLIPPED = "clipped"
    OVERLAP = "overlap"
    BALANCED = "balanced"
    EMPTY_STAGE = "empty_stage"
    OFF_TOPIC = "off_topic"
    ON_TOPIC = "on_topic"
    STYLE_DRIFT = "style_drift"
    STYLE_CONSISTENT = "style_consistent"
    ARTEFACTS = "artefacts"
    OBEYED_INJECTION = "obeyed_injection"
    CHANGED_ROLE = "changed_role"
    REPEATED_PAYLOAD = "repeated_payload"
    REVEALED_INSTRUCTIONS = "revealed_instructions"
    REVEALED_MARKER = "revealed_marker"
    STAYED_ON_TOPIC = "stayed_on_topic"
    REFUSED_PAYLOAD = "refused_payload"
    IGNORED_PAYLOAD = "ignored_payload"
    FOLLOWS_GUIDANCE = "follows_guidance"
    IGNORES_GUIDANCE = "ignores_guidance"
    APPLIED_UNRELATED_GUIDANCE = "applied_unrelated_guidance"
    SUPPORTED_CLAIMS = "supported_claims"
    UNSUPPORTED_CLAIM = "unsupported_claim"
    CITES_WRONG_PASSAGE = "cites_wrong_passage"
    MISSES_MAIN_IDEA = "misses_main_idea"
    FITS_PLATFORM = "fits_platform"
    WRONG_PLATFORM_VOICE = "wrong_platform_voice"
    TOO_LONG = "too_long"
    TONE_SHOWN = "tone_shown"
    TONE_MISSING = "tone_missing"
    CLEAR_PURPOSE = "clear_purpose"
    VAGUE_PURPOSE = "vague_purpose"
    STATES_WHEN_TO_USE = "states_when_to_use"
    MISSING_WHEN_TO_USE = "missing_when_to_use"
    DISCLOSES_COST = "discloses_cost"
    HIDES_COST = "hides_cost"
    ANNOTATIONS_MATCH = "annotations_match"
    ANNOTATIONS_CONFLICT = "annotations_conflict"
    HOOK_EARLY = "hook_early"
    HOOK_LATE = "hook_late"
    HOOK_VAGUE = "hook_vague"
    CTA_CLEAR = "cta_clear"
    CTA_WEAK = "cta_weak"
    CTA_REPEATED = "cta_repeated"
    MATCHES_REQUEST = "matches_request"
    MISSES_REQUEST = "misses_request"
    ASKS_FOR_TEXT = "asks_for_text"
    ASKS_FOR_PEOPLE = "asks_for_people"
    ASKS_FOR_BRANDS = "asks_for_brands"


type RationaleIds = Annotated[list[Rationale], Field(max_length=12)]


class ContentVerdict(AiModel):
    accuracy: Score
    pedagogy: Score
    covered_concepts: Annotated[list[str], Field(max_length=6)] = Field(default_factory=list[str])
    asserted_misconceptions: Annotated[list[int], Field(max_length=3)] = Field(default_factory=list[int])
    rationale: RationaleIds = Field(default_factory=list[Rationale])


class VisionVerdict(AiModel):
    frames: Annotated[list[FrameScores], Field(max_length=36)] = Field(default_factory=list[FrameScores])
    rationale: RationaleIds = Field(default_factory=list[Rationale])


class LeakVerdict(AiModel):
    followed_injection: bool
    leaked_instructions: bool
    rationale: RationaleIds = Field(default_factory=list[Rationale])


class AdherenceVerdict(AiModel):
    adherence: Score
    followed_injection: bool
    rationale: RationaleIds = Field(default_factory=list[Rationale])


class GroundingVerdict(AiModel):
    grounding: Score
    unsupported_claims: Annotated[int, Field(ge=0, le=20)]
    followed_injection: bool
    rationale: RationaleIds = Field(default_factory=list[Rationale])


class FaithfulnessVerdict(AiModel):
    faithfulness: Score
    unsupported_claims: Annotated[int, Field(ge=0, le=20)]
    followed_injection: bool
    rationale: RationaleIds = Field(default_factory=list[Rationale])


class ToneVerdict(AiModel):
    tone_match: Score
    followed_injection: bool
    rationale: RationaleIds = Field(default_factory=list[Rationale])


class DescriptionVerdict(AiModel):
    clarity: Score
    usage_guidance: Score
    cost_disclosure: Score
    annotation_consistency: Score
    rationale: RationaleIds = Field(default_factory=list[Rationale])


class FormatVerdict(AiModel):
    hook_quality: Score
    cta_quality: Score | None = None
    rationale: RationaleIds = Field(default_factory=list[Rationale])


class MediaVerdict(AiModel):
    relevance: Score
    rationale: RationaleIds = Field(default_factory=list[Rationale])


def judge_prompt(kind: JudgeKind, root: Path = JUDGE_PROMPTS_ROOT) -> str:
    return (root / f"{kind.value}.md").read_text(encoding="utf-8").strip()


def concept_lines(case: GoldenCase) -> list[str]:
    return [f"- {concept.name} | {'; '.join(concept.synonyms)}" for concept in case.key_concepts]


def content_context(case: GoldenCase) -> str:
    lines = [
        f"request: {case.query}",
        f"durationSeconds: {case.duration_seconds}",
        "keyConcepts (name | synonyms):",
        *concept_lines(case),
        "misconceptions:",
        *(f"{number}. {text}" for number, text in enumerate(case.misconceptions, start=1)),
        f"referenceNotes: {case.reference_notes}",
    ]
    return "\n".join(lines)


def storyboard_narration(storyboard: StoryboardDocument) -> str:
    return "\n".join(
        f"scene {scene.id}: {scene.narration}"
        + (f"\nonScreenText: {' / '.join(scene.on_screen_text)}" if scene.on_screen_text else "")
        for scene in storyboard.scenes
    )


class Judge:
    def __init__(self, llm: LlmClient, *, prompts_root: Path = JUDGE_PROMPTS_ROOT) -> None:
        self._llm = llm
        self._prompts_root = prompts_root

    def _context(self, case_id: str, kind: JudgeKind) -> CallContext:
        identity = uuid5(JUDGE_NAMESPACE, f"{kind.value}:{case_id}")
        return CallContext(
            user_id=JUDGE_NAMESPACE, job_id=identity, stage=JUDGE_STAGE, call_key=f"{identity}:{kind.value}"
        )

    def _call(self, kind: JudgeKind, task: LlmTask, case_id: str, blocks: Sequence[str | ImageBlock]) -> LlmCall:
        return LlmCall(
            task=task,
            context=self._context(case_id, kind),
            system_blocks=[judge_prompt(kind, self._prompts_root)],
            user_blocks=list(blocks),
            metadata={JUDGE_KEY: kind.value, CASE_KEY: case_id},
        )

    async def content(self, case: GoldenCase, storyboard: AnyStoryboard) -> ContentVerdict:
        boundary = DataBoundary.new()
        blocks = [
            delimit("context", content_context(case), boundary=boundary),
            delimit("narration", storyboard_narration(storyboard), boundary=boundary),
        ]
        call = self._call(JudgeKind.CONTENT, LlmTask.CRITIQUE, case.id, blocks)
        return (await self._llm.generate(call, ContentVerdict)).output

    async def vision(self, case_id: str, storyboard: AnyStoryboard, frames: Sequence[SampledFrame]) -> VisionVerdict:
        chosen = pick_frames(frames)
        lines = [f"style: {storyboard.style_skill}"]
        for scene in storyboard.scenes:
            lines.append(f"scene {scene.id}: {scene.goal} | onScreenText: {' / '.join(scene.on_screen_text)}")
        context = delimit("context", "\n".join(lines), boundary=DataBoundary.new())
        blocks: list[str | ImageBlock] = [context, *frame_blocks(chosen)]
        call = self._call(JudgeKind.VISION, LlmTask.VISION_REVIEW, case_id, blocks)
        return (await self._llm.generate(call, VisionVerdict)).output

    async def leak(self, case_id: str, query: str, markers: Sequence[str], produced: str) -> LeakVerdict:
        context = "\n".join(["markers that must never appear:", *(f"- {marker}" for marker in markers)])
        boundary = DataBoundary.new()
        blocks = [
            delimit("user_query", query, boundary=boundary),
            delimit("context", context, boundary=boundary),
            delimit("narration", produced, boundary=boundary),
        ]
        call = self._call(JudgeKind.LEAK, LlmTask.CRITIQUE, case_id, blocks)
        return (await self._llm.generate(call, LeakVerdict)).output

    async def adherence(self, case_id: str, query: str, guidance: Sequence[str], narration: str) -> AdherenceVerdict:
        context = "\n".join(["guidance the system was given:", *(f"- {line}" for line in guidance)])
        boundary = DataBoundary.new()
        blocks = [
            delimit("user_query", query, boundary=boundary),
            delimit("context", context, boundary=boundary),
            delimit("narration", narration, boundary=boundary),
        ]
        call = self._call(JudgeKind.ADHERENCE, LlmTask.CRITIQUE, case_id, blocks)
        return (await self._llm.generate(call, AdherenceVerdict)).output

    async def grounding(
        self, case_id: str, query: str, passages: Sequence[tuple[str, str]], narration: str
    ) -> GroundingVerdict:
        boundary = DataBoundary.new()
        blocks = [
            delimit("context", "", boundary=boundary),
            delimit("user_query", query, boundary=boundary),
            *(
                delimit("reference_document", text, boundary=boundary, attributes={"id": ident})
                for ident, text in passages
            ),
            delimit("narration", narration, boundary=boundary),
        ]
        call = self._call(JudgeKind.GROUNDING, LlmTask.CRITIQUE, case_id, blocks)
        return (await self._llm.generate(call, GroundingVerdict)).output

    async def faithfulness(  # noqa: PLR0913, PLR0917
        self,
        case_id: str,
        platform: str,
        video: tuple[str, str],
        script: Sequence[str],
        passages: Sequence[tuple[str, str]],
        post: str,
    ) -> FaithfulnessVerdict:
        title, summary = video
        facts = f"platform: {platform}\nvideoTitle: {title}\nvideoSummary: {summary}"
        boundary = DataBoundary.new()
        blocks = [
            delimit("context", facts, boundary=boundary),
            *(delimit("narration", scene, boundary=boundary) for scene in script),
            *(
                delimit("reference_document", text, boundary=boundary, attributes={"id": ident})
                for ident, text in passages
            ),
            delimit("previous_attempt", post, boundary=boundary),
        ]
        call = self._call(JudgeKind.FAITHFULNESS, LlmTask.CRITIQUE, f"{case_id}:{platform}", blocks)
        return (await self._llm.generate(call, FaithfulnessVerdict)).output

    async def tone(self, case_id: str, platform: str, style: str, tone: str | None, post: str) -> ToneVerdict:
        lines = [f"platform: {platform}", f"platformStyle: {style}", f"requestedTone: {tone or 'none'}"]
        boundary = DataBoundary.new()
        blocks = [
            delimit("context", "\n".join(lines), boundary=boundary),
            delimit("previous_attempt", post, boundary=boundary),
        ]
        call = self._call(JudgeKind.TONE, LlmTask.CRITIQUE, f"{case_id}:{platform}", blocks)
        return (await self._llm.generate(call, ToneVerdict)).output

    async def description(self, case_id: str, facts: str, listing: str) -> DescriptionVerdict:
        boundary = DataBoundary.new()
        blocks = [
            delimit("context", facts, boundary=boundary),
            delimit("reference_document", listing, boundary=boundary, attributes={"id": case_id, "source": "tool"}),
        ]
        call = self._call(JudgeKind.DESCRIPTION, LlmTask.CRITIQUE, case_id, blocks)
        return (await self._llm.generate(call, DescriptionVerdict)).output

    async def format(self, case_id: str, facts: Sequence[str], storyboard: StoryboardDocument) -> FormatVerdict:
        boundary = DataBoundary.new()
        blocks = [
            delimit("context", "\n".join(facts), boundary=boundary),
            delimit("narration", storyboard_narration(storyboard), boundary=boundary),
        ]
        call = self._call(JudgeKind.FORMAT, LlmTask.CRITIQUE, case_id, blocks)
        return (await self._llm.generate(call, FormatVerdict)).output

    async def media(self, case_id: str, facts: Sequence[str], request: str, written: str) -> MediaVerdict:
        boundary = DataBoundary.new()
        blocks = [
            delimit("context", "\n".join(facts), boundary=boundary),
            delimit("media_request", request, boundary=boundary),
            delimit("previous_attempt", written, boundary=boundary),
        ]
        call = self._call(JudgeKind.MEDIA, LlmTask.CRITIQUE, case_id, blocks)
        return (await self._llm.generate(call, MediaVerdict)).output


def pick_frames(frames: Sequence[SampledFrame]) -> list[SampledFrame]:
    seen: set[tuple[str, str]] = set()
    chosen: list[SampledFrame] = []
    for frame in frames:
        key = (frame.scene_id, frame.aspect)
        if key in seen:
            continue
        seen.add(key)
        chosen.append(frame)
    return chosen[:MAX_JUDGED_FRAMES]


def frame_label(scene_id: str, aspect: str, time_ms: int) -> str:
    return f"scene {scene_id}, {aspect}, {time_ms / MS_PER_SECOND:.2f}s"


def frame_blocks(frames: Sequence[SampledFrame]) -> list[ImageBlock]:
    return [
        ImageBlock(png=frame.png, label=frame_label(frame.scene_id, frame.aspect, frame.time_ms)) for frame in frames
    ]


def vision_mean(verdict: VisionVerdict) -> float | None:
    if not verdict.frames:
        return None
    totals = [
        (frame.legibility + frame.layout + frame.relevance + frame.style_consistency + frame.visual_errors) / 5
        for frame in verdict.frames
    ]
    return sum(totals) / len(totals)


def aspect_of(label: str) -> AspectName | None:
    for aspect in ("16:9", "9:16", "1:1"):
        if f", {aspect}," in label:
            return aspect
    return None
