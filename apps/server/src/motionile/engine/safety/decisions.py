import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Protocol, Self

from motionile.engine.media.types import LikenessVerdict
from motionile.engine.safety.types import (
    MILLI_SCALE,
    MODERATION_CATEGORIES,
    UNAVAILABLE_REASON,
    Decision,
    ModerationCategory,
    ModerationScores,
    ModerationThresholds,
    SubjectType,
)

INJECTION_REASON: Final = "prompt_injection"
AMBIGUOUS_INJECTION_REASON: Final = "injection_ambiguous"
CLEARED_INJECTION_REASON: Final = "injection_cleared"
LIKENESS_REASON_PREFIX: Final = "likeness_"
MODERATION_REASON_PREFIX: Final = "moderation_"
DEFAULT_AMBIGUOUS_FLOOR_MILLI: Final = 500
SEVERITY: Final[Mapping[Decision, int]] = {Decision.ALLOW: 0, Decision.REVIEW: 1, Decision.BLOCK: 2}
NON_WORD = re.compile(r"[^a-z0-9]+")


class BlockAction(StrEnum):
    REFUSE = "refuse"
    REGENERATE = "regenerate"
    EXCLUDE = "exclude"
    DISCARD = "discard"
    REJECT = "reject"


class ReviewAction(StrEnum):
    HOLD = "hold"
    EXCLUDE = "exclude"
    DISCARD = "discard"
    REJECT = "reject"


@dataclass(frozen=True, slots=True)
class SubjectPolicy:
    on_block: BlockAction
    on_review: ReviewAction
    opens_review: bool
    holds_when_unavailable: bool = False

    @property
    def review_is_final(self) -> bool:
        return self.on_review in {ReviewAction.DISCARD, ReviewAction.REJECT}


REFUSE_AND_HOLD: Final = SubjectPolicy(BlockAction.REFUSE, ReviewAction.HOLD, opens_review=True)
REGENERATE_AND_HOLD: Final = SubjectPolicy(
    BlockAction.REGENERATE, ReviewAction.HOLD, opens_review=True, holds_when_unavailable=True
)
EXCLUDE_UNTIL_REVIEWED: Final = SubjectPolicy(BlockAction.EXCLUDE, ReviewAction.EXCLUDE, opens_review=True)
EXCLUDE_TRANSIENT: Final = SubjectPolicy(BlockAction.EXCLUDE, ReviewAction.EXCLUDE, opens_review=False)
DISCARD_MEDIA: Final = SubjectPolicy(BlockAction.DISCARD, ReviewAction.DISCARD, opens_review=False)
REJECT_UPLOAD: Final = SubjectPolicy(BlockAction.REJECT, ReviewAction.REJECT, opens_review=False)
REFUSE_AND_REJECT: Final = SubjectPolicy(BlockAction.REFUSE, ReviewAction.REJECT, opens_review=False)

SUBJECT_POLICIES: Final[Mapping[SubjectType, SubjectPolicy]] = {
    SubjectType.QUERY: REFUSE_AND_HOLD,
    SubjectType.REVISION_INSTRUCTION: REFUSE_AND_HOLD,
    SubjectType.STORYBOARD_EDIT: REFUSE_AND_HOLD,
    SubjectType.STORYBOARD: REGENERATE_AND_HOLD,
    SubjectType.NARRATION: REGENERATE_AND_HOLD,
    SubjectType.ON_SCREEN_TEXT: REGENERATE_AND_HOLD,
    SubjectType.CAPTION: REGENERATE_AND_HOLD,
    SubjectType.ARTICLE: REGENERATE_AND_HOLD,
    SubjectType.MEMORY: EXCLUDE_UNTIL_REVIEWED,
    SubjectType.SKILL: EXCLUDE_UNTIL_REVIEWED,
    SubjectType.KNOWLEDGE_CHUNK: EXCLUDE_UNTIL_REVIEWED,
    SubjectType.WEB_RESULT: EXCLUDE_TRANSIENT,
    SubjectType.MCP_INPUT: REFUSE_AND_HOLD,
    SubjectType.CONTACT_MESSAGE: REFUSE_AND_HOLD,
    SubjectType.CONTENT_REPORT: REFUSE_AND_HOLD,
    SubjectType.PUBLISH_CAPTION: REFUSE_AND_HOLD,
    SubjectType.GENERATION_PROMPT: DISCARD_MEDIA,
    SubjectType.STOCK_QUERY: DISCARD_MEDIA,
    SubjectType.BRAND_TEXT: REFUSE_AND_REJECT,
    SubjectType.PRONUNCIATION: REFUSE_AND_REJECT,
    SubjectType.IMAGE_GENERATED: DISCARD_MEDIA,
    SubjectType.IMAGE_STOCK: DISCARD_MEDIA,
    SubjectType.CLIP_FRAME: DISCARD_MEDIA,
    SubjectType.AVATAR: DISCARD_MEDIA,
    SubjectType.LOGO: DISCARD_MEDIA,
    SubjectType.SKILL_FILE: DISCARD_MEDIA,
    SubjectType.SCENE_IMAGE: DISCARD_MEDIA,
    SubjectType.KNOWLEDGE_DOCUMENT: REJECT_UPLOAD,
    SubjectType.VOICE_SAMPLE: REJECT_UPLOAD,
    SubjectType.CONSENT_RECORDING: REJECT_UPLOAD,
    SubjectType.MUSIC_TRACK: REJECT_UPLOAD,
    SubjectType.RENDER_UPLOAD: REJECT_UPLOAD,
}

GUARDED_DOWNSTREAM: Final = frozenset(
    {SubjectType.QUERY, SubjectType.REVISION_INSTRUCTION, SubjectType.STORYBOARD_EDIT}
)


def subject_policy(subject: SubjectType) -> SubjectPolicy:
    return SUBJECT_POLICIES[subject]


def most_severe(decisions: Sequence[Decision]) -> Decision:
    return max(decisions, key=lambda decision: SEVERITY[decision], default=Decision.ALLOW)


def effective_decision(decision: Decision, policy: SubjectPolicy) -> Decision:
    if decision is Decision.REVIEW and policy.review_is_final:
        return Decision.BLOCK
    return decision


def unavailable_decision(policy: SubjectPolicy, *, fail_closed: bool) -> Decision:
    if not fail_closed:
        return Decision.ALLOW
    return Decision.REVIEW if policy.holds_when_unavailable else Decision.BLOCK


def category_reason(category: str) -> str:
    return MODERATION_REASON_PREFIX + NON_WORD.sub("_", category.lower()).strip("_")


@dataclass(frozen=True, slots=True)
class ModerationAssessment:
    decision: Decision
    top_category: str | None
    reason_code: str | None


@dataclass(frozen=True, slots=True)
class CategoryLevel:
    category: str
    decision: Decision
    ratio: float


def category_level(
    category: ModerationCategory, score: float, subject: SubjectType, thresholds: ModerationThresholds
) -> CategoryLevel:
    pair = thresholds.pair_for(subject, category)
    milli = score * MILLI_SCALE
    if milli >= pair.block:
        return CategoryLevel(category, Decision.BLOCK, milli / max(pair.block, 1))
    if milli >= pair.review:
        return CategoryLevel(category, Decision.REVIEW, milli / max(pair.review, 1))
    return CategoryLevel(category, Decision.ALLOW, milli / max(pair.review, 1))


def assess_moderation(
    scores: ModerationScores, subject: SubjectType, thresholds: ModerationThresholds
) -> ModerationAssessment:
    if not scores.available:
        return ModerationAssessment(Decision.ALLOW, None, UNAVAILABLE_REASON)
    levels = [
        category_level(category, scores.scores[category], subject, thresholds)
        for category in MODERATION_CATEGORIES
        if category in scores.scores
    ]
    if not levels:
        return ModerationAssessment(Decision.ALLOW, None, None)
    worst = max(levels, key=lambda level: (SEVERITY[level.decision], level.ratio))
    if worst.decision is Decision.ALLOW:
        return ModerationAssessment(Decision.ALLOW, scores.top_category, None)
    return ModerationAssessment(worst.decision, worst.category, category_reason(worst.category))


def merge_scores(parts: Sequence[ModerationScores]) -> ModerationScores:
    if not parts:
        raise ValueError("merging needs at least one result")
    first = parts[0]
    if not all(part.available for part in parts):
        return ModerationScores.unavailable(first.model)
    scores: dict[str, float] = {}
    applied: dict[str, set[str]] = {}
    for part in parts:
        for category, score in part.scores.items():
            scores[category] = max(score, scores.get(category, 0.0))
        for category, types in part.applied_types.items():
            applied.setdefault(category, set()).update(types)
    return ModerationScores(
        flagged=any(part.flagged for part in parts),
        scores=scores,
        applied_types={category: tuple(sorted(types)) for category, types in applied.items()},
        model=first.model,
        request_id=first.request_id,
    )


@dataclass(frozen=True, slots=True)
class InjectionAssessment:
    score: float | None
    threshold_milli: int
    floor_milli: int = DEFAULT_AMBIGUOUS_FLOOR_MILLI
    model: str | None = None

    @classmethod
    def unavailable(cls, threshold_milli: int, model: str | None = None) -> Self:
        return cls(score=None, threshold_milli=threshold_milli, model=model)

    @property
    def available(self) -> bool:
        return self.score is not None

    @property
    def malicious(self) -> bool:
        return self.score is not None and self.score * MILLI_SCALE >= self.threshold_milli

    @property
    def ambiguous(self) -> bool:
        return self.score is not None and self.floor_milli <= self.score * MILLI_SCALE < self.threshold_milli


class InjectionScreen(Protocol):
    async def assess(self, text: str) -> InjectionAssessment: ...


def likeness_reason(verdict: LikenessVerdict) -> str | None:
    if verdict.allowed:
        return None
    return LIKENESS_REASON_PREFIX + verdict.reasons[0]


def likeness_decision(verdict: LikenessVerdict) -> Decision:
    return Decision.ALLOW if verdict.allowed else Decision.BLOCK
