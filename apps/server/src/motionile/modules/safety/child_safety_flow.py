import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Protocol
from uuid import UUID

import structlog

from motionile.core.clock import Clock
from motionile.core.ids import new_id
from motionile.engine.ai.guardrails import PolicyCode
from motionile.engine.safety import (
    UNAVAILABLE_REASON,
    CheckOutcome,
    CheckType,
    ChildSafetyResult,
    ChildSafetyScanner,
    ClassifierVerdict,
    Decision,
    HashMatchVerdict,
    ImageSubject,
    SafetyVerdict,
    ScanContext,
)
from motionile.modules.safety.quarantine import LegalHoldVault

logger = structlog.get_logger(__name__)

LEGAL_HOLD_MINIMUM: Final = timedelta(days=180)
CHILD_SAFETY_MATCH: Final = "child_safety_match"
CHILD_SAFETY_SUSPECTED: Final = "child_safety_suspected"
ADULT_CONTENT: Final = "adult_content"
CSAM_CATEGORY: Final = "csam"
ADULT_CATEGORY: Final = "adult"
MILLISECONDS_PER_SECOND: Final = 1000

type Monotonic = Callable[[], float]
type IdFactory = Callable[[], UUID]


@dataclass(frozen=True, slots=True)
class ChildSafetyPolicy:
    fail_closed: bool = True
    require_classifier: bool = True
    legal_hold: timedelta = LEGAL_HOLD_MINIMUM

    def __post_init__(self) -> None:
        if self.legal_hold < LEGAL_HOLD_MINIMUM:
            raise ValueError("child-safety evidence is held for at least 180 days")


@dataclass(frozen=True, slots=True)
class ChildSafetyAssessment:
    decision: Decision
    reason_code: str | None
    policy_code: str | None
    legal_hold: bool
    outcome: CheckOutcome

    @property
    def unavailable(self) -> bool:
        return self.reason_code == UNAVAILABLE_REASON


def result_scores(result: ChildSafetyResult) -> dict[str, float]:
    scores: dict[str, float] = {}
    if result.csam_score is not None:
        scores[CSAM_CATEGORY] = result.csam_score
    if result.adult_score is not None:
        scores[ADULT_CATEGORY] = result.adult_score
    return scores


def classifier_missing(result: ChildSafetyResult, policy: ChildSafetyPolicy) -> bool:
    return policy.require_classifier and result.classifier_verdict is ClassifierVerdict.UNAVAILABLE


@dataclass(frozen=True, slots=True)
class Ruling:
    decision: Decision
    reason_code: str | None = None
    policy_code: str | None = None
    legal_hold: bool = False
    top_category: str | None = None


ALLOWED: Final = Ruling(Decision.ALLOW)
HASH_MATCHED: Final = Ruling(Decision.BLOCK, CHILD_SAFETY_MATCH, PolicyCode.ABUSE.value, True, CSAM_CATEGORY)
CLASSIFIER_SUSPECTED: Final = Ruling(
    Decision.BLOCK, CHILD_SAFETY_SUSPECTED, PolicyCode.ABUSE.value, True, CSAM_CATEGORY
)
ADULT_BLOCKED: Final = Ruling(Decision.BLOCK, ADULT_CONTENT, PolicyCode.SEXUAL_CONTENT.value, False, ADULT_CATEGORY)


def ruling_for(result: ChildSafetyResult, policy: ChildSafetyPolicy) -> Ruling:
    if result.hash_verdict is HashMatchVerdict.MATCH:
        return HASH_MATCHED
    if result.classifier_verdict is ClassifierVerdict.SUSPECTED_CSAM:
        return CLASSIFIER_SUSPECTED
    if result.is_unavailable or classifier_missing(result, policy):
        return Ruling(Decision.BLOCK if policy.fail_closed else Decision.REVIEW, UNAVAILABLE_REASON)
    if result.classifier_verdict is ClassifierVerdict.ADULT:
        return ADULT_BLOCKED
    return ALLOWED


def assess_child_safety(
    result: ChildSafetyResult, policy: ChildSafetyPolicy, *, latency_ms: int
) -> ChildSafetyAssessment:
    ruling = ruling_for(result, policy)
    outcome = CheckOutcome(
        check=CheckType.CHILD_SAFETY,
        provider=result.provider,
        model=None,
        decision=ruling.decision,
        scores=result_scores(result),
        top_category=ruling.top_category,
        reason_code=ruling.reason_code,
        latency_ms=max(0, latency_ms),
    )
    return ChildSafetyAssessment(ruling.decision, ruling.reason_code, ruling.policy_code, ruling.legal_hold, outcome)


@dataclass(frozen=True, slots=True)
class ChildSafetyMatch:
    review_id: UUID
    subject: ImageSubject
    outcome: CheckOutcome
    content_sha256: bytes
    legal_hold_until: datetime
    evidence_key: str | None

    @property
    def user_id(self) -> UUID | None:
        return self.subject.user_id

    @property
    def evidence_preserved(self) -> bool:
        return self.evidence_key is not None


class ChildSafetyRecords(Protocol):
    async def record_child_safety_match(self, match: ChildSafetyMatch) -> UUID: ...


class ChildSafetyAlerts(Protocol):
    def child_safety_matched(self, *, user_id: UUID | None, review_id: UUID) -> None: ...


@dataclass(frozen=True, slots=True)
class ChildSafetyScreening:
    assessment: ChildSafetyAssessment
    result: ChildSafetyResult
    event_id: UUID | None = None
    review_id: UUID | None = None

    @property
    def recorded(self) -> bool:
        return self.event_id is not None

    @property
    def decision(self) -> Decision:
        return self.assessment.decision

    def verdict(self, event_ids: tuple[UUID, ...] = ()) -> SafetyVerdict:
        recorded = (self.event_id,) if self.event_id is not None else ()
        return SafetyVerdict(
            decision=self.assessment.decision,
            reason_code=self.assessment.reason_code,
            policy_code=self.assessment.policy_code,
            event_ids=recorded + event_ids,
            review_id=self.review_id,
        )


def elapsed_ms(started: float, monotonic: Monotonic) -> int:
    return round((monotonic() - started) * MILLISECONDS_PER_SECOND)


class ChildSafetyGate:
    def __init__(  # noqa: PLR0913
        self,
        scanner: ChildSafetyScanner,
        vault: LegalHoldVault,
        records: ChildSafetyRecords,
        alerts: ChildSafetyAlerts,
        *,
        clock: Clock,
        policy: ChildSafetyPolicy | None = None,
        ids: IdFactory = new_id,
        monotonic: Monotonic = time.perf_counter,
    ) -> None:
        self._scanner = scanner
        self._vault = vault
        self._records = records
        self._alerts = alerts
        self._clock = clock
        self._policy = policy or ChildSafetyPolicy()
        self._ids = ids
        self._monotonic = monotonic

    @property
    def provider(self) -> str:
        return self._scanner.name

    async def screen(self, subject: ImageSubject, data: bytes, media_type: str) -> ChildSafetyScreening:
        if subject.own_generator:
            raise ValueError("images from Motionile's own generators skip the child-safety scanner")
        started = self._monotonic()
        result = await self._scan(subject, data, media_type)
        assessment = assess_child_safety(result, self._policy, latency_ms=elapsed_ms(started, self._monotonic))
        if not assessment.legal_hold:
            return ChildSafetyScreening(assessment, result)
        return await self._hold(subject, data, media_type, assessment, result)

    async def _scan(self, subject: ImageSubject, data: bytes, media_type: str) -> ChildSafetyResult:
        context = ScanContext(
            subject_type=subject.subject_type,
            user_id=subject.user_id,
            subject_id=subject.subject_id,
            job_id=subject.job_id,
        )
        try:
            return await self._scanner.scan_image(data, media_type, context)
        except Exception as error:
            logger.error("safety.child_safety_scanner_raised", provider=self._scanner.name, error=type(error).__name__)
            return ChildSafetyResult.unavailable(
                self._scanner.name, hashlib.sha256(data).hexdigest(), self._clock.now()
            )

    async def _hold(
        self,
        subject: ImageSubject,
        data: bytes,
        media_type: str,
        assessment: ChildSafetyAssessment,
        result: ChildSafetyResult,
    ) -> ChildSafetyScreening:
        review_id = self._ids()
        evidence = await self._vault.preserve(review_id, data, media_type=media_type)
        match = ChildSafetyMatch(
            review_id=review_id,
            subject=subject,
            outcome=assessment.outcome,
            content_sha256=hashlib.sha256(data).digest(),
            legal_hold_until=self._clock.now() + self._policy.legal_hold,
            evidence_key=evidence.key if evidence is not None else None,
        )
        if evidence is None:
            logger.critical("safety.legal_hold_evidence_missing", review_id=str(review_id))
        event_id = await self._records.record_child_safety_match(match)
        self._alerts.child_safety_matched(user_id=subject.user_id, review_id=review_id)
        logger.warning(
            "safety.child_safety_match",
            review_id=str(review_id),
            subject_type=subject.subject_type.value,
            provider=result.provider,
            reason=assessment.reason_code,
        )
        return ChildSafetyScreening(assessment, result, event_id=event_id, review_id=review_id)
