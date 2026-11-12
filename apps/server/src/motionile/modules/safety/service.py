import hashlib
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.errors import AppError
from motionile.core.ids import new_id
from motionile.core.metrics import emit_safety_check, emit_scanner_unavailable
from motionile.engine.ai.guardrails import PolicyCode
from motionile.engine.ai.llm.models import CallContext, Tracer
from motionile.engine.media.types import LikenessVerdict
from motionile.engine.safety import (
    UNAVAILABLE_REASON,
    CheckOutcome,
    CheckType,
    Decision,
    ImageSubject,
    MalwareResult,
    ModerationScores,
    SafetyVerdict,
    SubjectType,
    TextSubject,
)
from motionile.engine.safety.decisions import (
    AMBIGUOUS_INJECTION_REASON,
    CLEARED_INJECTION_REASON,
    GUARDED_DOWNSTREAM,
    INJECTION_REASON,
    SEVERITY,
    InjectionAssessment,
    assess_moderation,
    effective_decision,
    likeness_decision,
    likeness_reason,
    merge_scores,
    subject_policy,
    unavailable_decision,
)
from motionile.engine.safety.normalize import normalize_untrusted
from motionile.engine.safety.windows import moderation_windows, text_windows
from motionile.modules.safety.child_safety_flow import (
    ChildSafetyAssessment,
    ChildSafetyGate,
    ChildSafetyMatch,
    ChildSafetyPolicy,
    ChildSafetyScreening,
)
from motionile.modules.safety.events import ChildSafetyMatched, SafetyReviewOpened
from motionile.modules.safety.exceptions import (
    IMAGE_UPLOADS_UNAVAILABLE_REASON,
    MALWARE_REASON,
    SCAN_TOO_LARGE_REASON,
)
from motionile.modules.safety.ports import (
    AccountSuspender,
    CheckUsage,
    Publisher,
    SafetyScanners,
    SafetyStore,
    StoreFactory,
    Transaction,
    UsageSink,
)
from motionile.modules.safety.quarantine import LegalHoldVault
from motionile.modules.safety.repository import NewEvent, NewReview
from motionile.modules.safety.thresholds import PolicySource, SafetyPolicy, category_policy

EXCERPT_CHARS: Final = 200
SCORE_DIGITS: Final = 4
REQUEST_ID_CHARS: Final = 128
INJECTION_PROVIDER: Final = "prompt_guard"
LIKENESS_PROVIDER_FALLBACK: Final = "likeness_rules"
MODERATION_STAGE: Final = "moderation"
MALICIOUS_SCORE_KEY: Final = "malicious"
USER_UPLOAD_SUBJECTS: Final = frozenset(
    {SubjectType.AVATAR, SubjectType.LOGO, SubjectType.SKILL_FILE, SubjectType.SCENE_IMAGE}
)

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class SafetyDeps:
    transaction: Transaction
    store: StoreFactory
    policy: PolicySource
    scanners: SafetyScanners
    vault: LegalHoldVault
    suspender: AccountSuspender
    usage: UsageSink
    tracer: Tracer
    publish: Publisher
    clock: Clock
    child_safety_configured: bool


@dataclass(frozen=True, slots=True)
class CheckRecord:
    check: CheckType
    provider: str
    model: str | None
    decision: Decision
    latency_ms: int
    reason_code: str | None = None
    policy_code: str | None = None
    top_category: str | None = None
    scores: Mapping[str, float] = field(default_factory=dict[str, float])
    request_id: str | None = None

    @property
    def unavailable(self) -> bool:
        return self.reason_code == UNAVAILABLE_REASON


@dataclass(frozen=True, slots=True)
class SubjectMeta:
    subject_type: SubjectType
    user_id: UUID | None
    job_id: UUID | None
    subject_id: UUID | None


@dataclass(slots=True)
class Entry:
    meta: SubjectMeta
    digest: bytes
    text: str | None = None
    records: list[CheckRecord] = field(default_factory=list[CheckRecord])

    @property
    def blocked(self) -> bool:
        return any(record.decision is Decision.BLOCK for record in self.records)


@dataclass(frozen=True, slots=True)
class MediaInput:
    subject: ImageSubject
    data: bytes
    media_type: str

    @property
    def digest(self) -> bytes:
        return hashlib.sha256(self.data).digest()


@dataclass(frozen=True, slots=True)
class Plan:
    events: list[NewEvent]
    review: NewReview | None
    usages: list[CheckUsage]
    verdict: SafetyVerdict


def elapsed_ms(started: float) -> int:
    return max(int((time.perf_counter() - started) * 1000), 0)


def rounded(scores: Mapping[str, float]) -> dict[str, float]:
    return {category: round(score, SCORE_DIGITS) for category, score in scores.items()}


def text_meta(subject: TextSubject) -> SubjectMeta:
    return SubjectMeta(subject.subject_type, subject.user_id, subject.job_id, subject.subject_id)


def image_meta(subject: ImageSubject) -> SubjectMeta:
    return SubjectMeta(subject.subject_type, subject.user_id, subject.job_id, subject.subject_id)


def text_digest(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8")).digest()


def bounded_request_id(value: str | None) -> str | None:
    return value[:REQUEST_ID_CHARS] if value else None


def strongest(records: Sequence[CheckRecord]) -> CheckRecord | None:
    flagged = [record for record in records if record.decision is not Decision.ALLOW]
    return max(flagged, key=lambda record: SEVERITY[record.decision], default=None)


def moderation_record(
    scores: ModerationScores, meta: SubjectMeta, policy: SafetyPolicy, *, provider: str, latency_ms: int
) -> CheckRecord:
    rules = subject_policy(meta.subject_type)
    if not scores.available:
        decision = unavailable_decision(rules, fail_closed=policy.fail_closed(CheckType.MODERATION))
        return CheckRecord(
            CheckType.MODERATION,
            provider,
            scores.model,
            effective_decision(decision, rules),
            latency_ms,
            reason_code=UNAVAILABLE_REASON,
        )
    assessment = assess_moderation(scores, meta.subject_type, policy.thresholds)
    decision = effective_decision(assessment.decision, rules)
    policy_code = category_policy(assessment.top_category) if decision is not Decision.ALLOW else None
    return CheckRecord(
        CheckType.MODERATION,
        provider,
        scores.model,
        decision,
        latency_ms,
        reason_code=assessment.reason_code,
        policy_code=policy_code.value if policy_code is not None else None,
        top_category=assessment.top_category,
        scores=rounded(scores.scores),
        request_id=bounded_request_id(scores.request_id),
    )


def malware_record(result: MalwareResult, policy: SafetyPolicy, *, provider: str, latency_ms: int) -> CheckRecord:
    if result.status == "clean":
        return CheckRecord(CheckType.MALWARE, provider, None, Decision.ALLOW, latency_ms)
    if result.status == "infected":
        logger.warning("safety.malware_detected", signature=result.signature)
        return CheckRecord(CheckType.MALWARE, provider, None, Decision.BLOCK, latency_ms, reason_code=MALWARE_REASON)
    if result.status == "too_large":
        return CheckRecord(
            CheckType.MALWARE, provider, None, Decision.BLOCK, latency_ms, reason_code=SCAN_TOO_LARGE_REASON
        )
    decision = Decision.BLOCK if policy.fail_closed(CheckType.MALWARE) else Decision.ALLOW
    return CheckRecord(CheckType.MALWARE, provider, None, decision, latency_ms, reason_code=UNAVAILABLE_REASON)


def outcome_record(
    outcome: CheckOutcome, *, request_id: str | None = None, policy_code: str | None = None
) -> CheckRecord:
    return CheckRecord(
        outcome.check,
        outcome.provider,
        outcome.model,
        outcome.decision,
        outcome.latency_ms,
        reason_code=outcome.reason_code,
        policy_code=policy_code,
        top_category=outcome.top_category,
        scores=rounded(outcome.scores),
        request_id=bounded_request_id(request_id),
    )


def screening_record(screening: ChildSafetyScreening, *, configured: bool) -> CheckRecord:
    assessment: ChildSafetyAssessment = screening.assessment
    record = outcome_record(
        assessment.outcome, request_id=screening.result.provider_request_id, policy_code=assessment.policy_code
    )
    if not assessment.unavailable:
        return record
    decision = Decision.BLOCK if record.decision is Decision.BLOCK else Decision.ALLOW
    reason = UNAVAILABLE_REASON if configured else IMAGE_UPLOADS_UNAVAILABLE_REASON
    return replace(record, decision=decision, reason_code=reason, policy_code=None)


def needs_child_safety_scan(subject: ImageSubject, *, configured: bool) -> bool:
    if subject.own_generator:
        return False
    return configured or subject.subject_type in USER_UPLOAD_SUBJECTS


def usage_key(event_id: UUID) -> str:
    return f"safety:{event_id}"


def excerpt_of(entry: Entry) -> str | None:
    if entry.text is None:
        return None
    excerpt = entry.text.strip()[:EXCERPT_CHARS].strip()
    return excerpt or None


def events_for(entry: Entry) -> list[NewEvent]:
    meta = entry.meta
    return [
        NewEvent(
            id=new_id(),
            user_id=meta.user_id,
            job_id=meta.job_id,
            subject_type=meta.subject_type.value,
            subject_id=meta.subject_id,
            check_type=record.check.value,
            provider=record.provider,
            model=record.model,
            decision=record.decision.value,
            reason_code=record.reason_code,
            top_category=record.top_category,
            content_sha256=entry.digest,
            latency_ms=record.latency_ms,
            category_scores=dict(record.scores),
            request_id=record.request_id,
        )
        for record in entry.records
    ]


def plan_for(entry: Entry) -> Plan:
    meta = entry.meta
    events = events_for(entry)
    final = strongest(entry.records)
    review: NewReview | None = None
    if final is not None and final.decision is Decision.REVIEW and subject_policy(meta.subject_type).opens_review:
        index = entry.records.index(final)
        events[index] = replace(events[index], excerpt=excerpt_of(entry))
        review = NewReview(
            id=new_id(),
            event_id=events[index].id,
            user_id=meta.user_id,
            job_id=meta.job_id,
            subject_type=meta.subject_type.value,
            subject_id=meta.subject_id,
        )
    usages = [
        CheckUsage(meta.user_id, meta.job_id, record.provider, record.model, usage_key(event.id))
        for record, event in zip(entry.records, events, strict=True)
        if meta.user_id is not None and record.check is CheckType.MODERATION and not record.unavailable
    ]
    verdict = SafetyVerdict(
        decision=final.decision if final is not None else Decision.ALLOW,
        reason_code=final.reason_code if final is not None else None,
        policy_code=final.policy_code if final is not None else None,
        event_ids=tuple(event.id for event in events),
        review_id=review.id if review is not None else None,
    )
    return Plan(events, review, usages, verdict)


def review_opened(review: NewReview) -> SafetyReviewOpened:
    return SafetyReviewOpened(
        review_id=review.id,
        subject_type=review.subject_type,
        subject_id=review.subject_id,
        job_id=review.job_id,
        user_id=review.user_id,
    )


async def resolve_visibility(store: SafetyStore, entries: Sequence[Entry]) -> None:
    users = await store.visible_users({entry.meta.user_id for entry in entries if entry.meta.user_id is not None})
    jobs = await store.visible_jobs({entry.meta.job_id for entry in entries if entry.meta.job_id is not None})
    for entry in entries:
        meta = entry.meta
        entry.meta = SubjectMeta(
            meta.subject_type,
            meta.user_id if meta.user_id in users else None,
            meta.job_id if meta.job_id in jobs else None,
            meta.subject_id,
        )


def emit_metrics(records: Sequence[CheckRecord]) -> None:
    for record in records:
        emit_safety_check(record.check.value, record.decision.value, latency_ms=record.latency_ms)
        if record.unavailable:
            emit_scanner_unavailable(record.check.value, record.provider)
        logger.info(
            "safety.checked",
            check=record.check.value,
            decision=record.decision.value,
            reason=record.reason_code,
            provider=record.provider,
        )


class ChildSafetyAlertLog:
    def child_safety_matched(self, *, user_id: UUID | None, review_id: UUID) -> None:
        logger.critical("safety.child_safety_alert", review_id=str(review_id), has_user=user_id is not None)


class SafetyService:
    def __init__(self, deps: SafetyDeps, session: AsyncSession | None = None) -> None:
        self._deps = deps
        self._session = session

    async def check_text(self, subject: TextSubject) -> SafetyVerdict:
        (verdict,) = await self.check_texts([subject])
        return verdict

    async def check_texts(self, subjects: Sequence[TextSubject]) -> list[SafetyVerdict]:
        if not subjects:
            return []
        policy = await self._deps.policy.policy()
        entries: list[Entry] = []
        for subject in subjects:
            normalized = normalize_untrusted(subject.text)
            entry = Entry(text_meta(subject), text_digest(normalized), text=normalized)
            if subject.untrusted and normalized.strip():
                entry.records.append(await self.injection_record(subject, normalized, policy))
            entries.append(entry)
        await self.moderate_entries([entry for entry in entries if entry.text and entry.text.strip()], policy)
        return await self.persist(entries)

    async def assess(self, text: str) -> InjectionAssessment:
        policy = await self._deps.policy.policy()
        return await self.injection_assessment(normalize_untrusted(text), policy)

    async def injection_assessment(self, text: str, policy: SafetyPolicy) -> InjectionAssessment:
        threshold = policy.injection_threshold_milli
        windows = text_windows(text)
        scored = await self._deps.scanners.injection.score(policy.injection_model, windows)
        if scored is None or len(scored.scores) != len(windows):
            return InjectionAssessment.unavailable(threshold, policy.injection_model)
        return InjectionAssessment(max(scored.scores, default=0.0), threshold, model=scored.model)

    async def injection_record(self, subject: TextSubject, text: str, policy: SafetyPolicy) -> CheckRecord:
        rules = subject_policy(subject.subject_type)
        started = time.perf_counter()
        assessment = await self.injection_assessment(text, policy)
        if assessment.score is None:
            decision = unavailable_decision(rules, fail_closed=policy.fail_closed(CheckType.INJECTION))
            return CheckRecord(
                CheckType.INJECTION,
                INJECTION_PROVIDER,
                assessment.model,
                effective_decision(decision, rules),
                elapsed_ms(started),
                reason_code=UNAVAILABLE_REASON,
            )
        if assessment.malicious:
            decision, reason = Decision.BLOCK, INJECTION_REASON
        elif assessment.ambiguous:
            decision, reason = await self.ambiguous_injection(subject, text)
        else:
            decision, reason = Decision.ALLOW, None
        decision = effective_decision(decision, rules)
        flagged = decision is not Decision.ALLOW
        return CheckRecord(
            CheckType.INJECTION,
            INJECTION_PROVIDER,
            assessment.model,
            decision,
            elapsed_ms(started),
            reason_code=reason,
            policy_code=PolicyCode.PROMPT_INJECTION.value if flagged else None,
            top_category=MALICIOUS_SCORE_KEY if flagged else None,
            scores={MALICIOUS_SCORE_KEY: round(assessment.score, SCORE_DIGITS)},
        )

    async def ambiguous_injection(self, subject: TextSubject, text: str) -> tuple[Decision, str]:
        if subject.subject_type in GUARDED_DOWNSTREAM:
            return Decision.ALLOW, AMBIGUOUS_INJECTION_REASON
        judge = self._deps.scanners.judge
        verdict = await judge.judge(subject, text) if judge is not None and subject.user_id is not None else None
        if verdict is True:
            return Decision.BLOCK, INJECTION_REASON
        if verdict is False:
            return Decision.ALLOW, CLEARED_INJECTION_REASON
        return Decision.REVIEW, AMBIGUOUS_INJECTION_REASON

    async def moderate_entries(self, entries: Sequence[Entry], policy: SafetyPolicy) -> None:
        pending = [entry for entry in entries if not entry.blocked]
        if not pending:
            return
        windows = [moderation_windows(entry.text or "") for entry in pending]
        moderator = self._deps.scanners.moderator
        started = time.perf_counter()
        results = await self.moderate_flat([window for group in windows for window in group])
        latency = elapsed_ms(started)
        offset = 0
        for entry, group in zip(pending, windows, strict=True):
            scores = merge_scores(results[offset : offset + len(group)])
            offset += len(group)
            entry.records.append(
                moderation_record(scores, entry.meta, policy, provider=moderator.name, latency_ms=latency)
            )

    async def moderate_flat(self, texts: Sequence[str]) -> list[ModerationScores]:
        moderator = self._deps.scanners.moderator
        try:
            results = await moderator.moderate_texts(texts)
        except Exception:
            logger.exception("safety.moderator_failed", provider=moderator.name)
            results = []
        if len(results) != len(texts):
            return [ModerationScores.unavailable(moderator.name) for _ in texts]
        return results

    async def check_image(self, subject: ImageSubject, data: bytes, media_type: str) -> SafetyVerdict:
        policy = await self._deps.policy.policy()
        media = MediaInput(subject, data, media_type)
        return await self.image_checks(media, policy, Entry(image_meta(subject), media.digest))

    async def screen_upload(
        self, subject: ImageSubject, data: bytes, media_type: str, *, is_image: bool
    ) -> SafetyVerdict:
        policy = await self._deps.policy.policy()
        media = MediaInput(subject, data, media_type)
        entry = Entry(image_meta(subject), media.digest)
        entry.records.append(await self.malware_check(data, policy))
        if entry.blocked or not is_image:
            (verdict,) = await self.persist([entry])
            return verdict
        return await self.image_checks(media, policy, entry)

    async def malware_check(self, data: bytes, policy: SafetyPolicy) -> CheckRecord:
        scanners = self._deps.scanners
        started = time.perf_counter()
        try:
            result = await scanners.malware.scan(data)
        except Exception:
            logger.exception("safety.malware_scanner_failed")
            result = MalwareResult(status="unavailable")
        return malware_record(result, policy, provider=scanners.malware_provider, latency_ms=elapsed_ms(started))

    def child_safety_gate(self, policy: SafetyPolicy) -> ChildSafetyGate:
        deps = self._deps
        return ChildSafetyGate(
            deps.scanners.child_safety,
            deps.vault,
            self,
            ChildSafetyAlertLog(),
            clock=deps.clock,
            policy=ChildSafetyPolicy(fail_closed=policy.fail_closed(CheckType.CHILD_SAFETY)),
        )

    async def image_checks(self, media: MediaInput, policy: SafetyPolicy, entry: Entry) -> SafetyVerdict:
        configured = self._deps.child_safety_configured
        if needs_child_safety_scan(media.subject, configured=configured):
            screening = await self.child_safety_gate(policy).screen(media.subject, media.data, media.media_type)
            if screening.recorded:
                prior = await self.persist([entry]) if entry.records else []
                return screening.verdict(event_ids=prior[0].event_ids if prior else ())
            entry.records.append(screening_record(screening, configured=configured))
        if not entry.blocked:
            entry.records.append(await self.image_moderation(media, policy, entry.meta))
        (verdict,) = await self.persist([entry])
        return verdict

    async def image_moderation(self, media: MediaInput, policy: SafetyPolicy, meta: SubjectMeta) -> CheckRecord:
        moderator = self._deps.scanners.moderator
        started = time.perf_counter()
        try:
            scores = await moderator.moderate_image(media.data, media.media_type, None)
        except Exception:
            logger.exception("safety.moderator_failed", provider=moderator.name)
            scores = ModerationScores.unavailable(moderator.name)
        return moderation_record(scores, meta, policy, provider=moderator.name, latency_ms=elapsed_ms(started))

    async def record_child_safety_match(self, match: ChildSafetyMatch) -> UUID:
        deps = self._deps
        entry = Entry(image_meta(match.subject), match.content_sha256, records=[outcome_record(match.outcome)])
        async with deps.transaction() as session:
            store = deps.store(session)
            await resolve_visibility(store, [entry])
            events = events_for(entry)
            await store.insert_events(events)
            meta = entry.meta
            await store.insert_review(
                NewReview(
                    id=match.review_id,
                    event_id=events[0].id,
                    user_id=meta.user_id,
                    job_id=meta.job_id,
                    subject_type=meta.subject_type.value,
                    subject_id=meta.subject_id,
                    is_restricted=True,
                    legal_hold_until=match.legal_hold_until,
                )
            )
            suspended = await self.suspend(session, meta.user_id)
            deps.publish(session, ChildSafetyMatched(user_id=meta.user_id, review_id=match.review_id))
        logger.warning(
            "safety.child_safety_recorded",
            review_id=str(match.review_id),
            preserved=match.evidence_preserved,
            suspended=suspended,
        )
        emit_metrics(entry.records)
        return events[0].id

    async def suspend(self, session: AsyncSession, user_id: UUID | None) -> bool:
        if user_id is None:
            return False
        try:
            return await self._deps.suspender.suspend(session, user_id)
        except AppError as error:
            logger.warning("safety.suspension_failed", code=error.code)
            return False

    async def record_likeness(
        self, subject: TextSubject, verdict: LikenessVerdict, *, provider: str | None = None, latency_ms: int = 0
    ) -> SafetyVerdict:
        normalized = normalize_untrusted(subject.text)
        decision = likeness_decision(verdict)
        blocked = decision is Decision.BLOCK
        record = CheckRecord(
            CheckType.LIKENESS,
            provider or LIKENESS_PROVIDER_FALLBACK,
            None,
            decision,
            max(latency_ms, 0),
            reason_code=likeness_reason(verdict),
            policy_code=PolicyCode.LIKENESS.value if blocked else None,
            top_category=verdict.reasons[0] if verdict.reasons else None,
            scores=dict.fromkeys(verdict.reasons, 1.0),
        )
        entry = Entry(text_meta(subject), text_digest(normalized), text=normalized, records=[record])
        (result,) = await self.persist([entry])
        return result

    async def excluded_subjects(self, subject_type: SubjectType, ids: Sequence[UUID]) -> frozenset[UUID]:
        if not ids:
            return frozenset()
        if self._session is not None:
            return frozenset(await self._deps.store(self._session).excluded(subject_type.value, ids))
        async with self._deps.transaction() as session:
            return frozenset(await self._deps.store(session).excluded(subject_type.value, ids))

    async def persist(self, entries: Sequence[Entry]) -> list[SafetyVerdict]:
        deps = self._deps
        async with deps.transaction() as session:
            store = deps.store(session)
            await resolve_visibility(store, entries)
            plans = [plan_for(entry) for entry in entries]
            await store.insert_events([event for plan in plans for event in plan.events])
            for plan in plans:
                if plan.review is not None:
                    await store.insert_review(plan.review)
                    deps.publish(session, review_opened(plan.review))
                for usage in plan.usages:
                    await deps.usage.record(session, usage)
        for entry, plan in zip(entries, plans, strict=True):
            emit_metrics(entry.records)
            self.trace(entry, plan)
        return [plan.verdict for plan in plans]

    def trace(self, entry: Entry, plan: Plan) -> None:
        meta = entry.meta
        if meta.user_id is None:
            return
        for record, event in zip(entry.records, plan.events, strict=True):
            if record.check is not CheckType.MODERATION:
                continue
            context = CallContext(meta.user_id, meta.job_id, MODERATION_STAGE, usage_key(event.id))
            span = self._deps.tracer.span(context, f"safety.{record.provider}", meta.subject_type.value)
            if record.unavailable:
                span.fail(UNAVAILABLE_REASON)
            else:
                span.set_output(record.decision.value)
            span.end()
