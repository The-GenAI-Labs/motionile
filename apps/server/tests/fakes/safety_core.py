from collections.abc import AsyncGenerator, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock, FrozenClock
from motionile.core.errors import ConflictError
from motionile.core.events import DomainEvent
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.engine.ai.llm.models import CallContext, LlmUsage, Span
from motionile.engine.safety import ChildSafetyScanner, Moderator, TextSubject
from motionile.engine.safety.child_safety import FakeChildSafetyScanner
from motionile.engine.safety.injection import FakeInjectionClassifier
from motionile.engine.safety.malware import FakeMalwareScanner
from motionile.engine.safety.moderation import FakeModerator
from motionile.modules.audit import AuditContext, AuditEvent
from motionile.modules.safety import ModerationEvent, SafetyReview
from motionile.modules.safety.ports import CheckUsage, SafetyScanners, ScoredWindows, StoredSetting
from motionile.modules.safety.quarantine import LegalHoldVault
from motionile.modules.safety.repository import DecisionCount, NewEvent, NewReview, Resolution, ReviewFilter, ReviewRow
from motionile.modules.safety.service import SafetyDeps, SafetyService
from motionile.modules.safety.thresholds import SafetyPolicy

NOW = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)


@asynccontextmanager
async def fake_transaction() -> AsyncGenerator[AsyncSession]:
    async with AsyncSession() as session:
        yield session


def event_row(event: NewEvent, created_at: datetime) -> ModerationEvent:
    return ModerationEvent(
        id=event.id,
        user_id=event.user_id,
        job_id=event.job_id,
        subject_type=event.subject_type,
        subject_id=event.subject_id,
        check_type=event.check_type,
        provider=event.provider,
        model=event.model,
        decision=event.decision,
        reason_code=event.reason_code,
        top_category=event.top_category,
        category_scores=dict(event.category_scores),
        content_sha256=event.content_sha256,
        excerpt=event.excerpt,
        request_id=event.request_id,
        latency_ms=event.latency_ms,
        created_at=created_at,
    )


def review_row(review: NewReview, created_at: datetime) -> SafetyReview:
    return SafetyReview(
        id=review.id,
        event_id=review.event_id,
        user_id=review.user_id,
        job_id=review.job_id,
        subject_type=review.subject_type,
        subject_id=review.subject_id,
        status="open",
        reviewer_id=None,
        notes=None,
        resolved_at=None,
        is_restricted=review.is_restricted,
        legal_hold_until=review.legal_hold_until,
        created_at=created_at,
        updated_at=created_at,
    )


@dataclass
class SafetyWorld:
    clock: Clock = field(default_factory=lambda: FrozenClock(NOW))
    users: set[UUID] = field(default_factory=set[UUID])
    jobs: set[UUID] = field(default_factory=set[UUID])
    events: list[ModerationEvent] = field(default_factory=list[ModerationEvent])
    reviews: list[SafetyReview] = field(default_factory=list[SafetyReview])

    def store(self, session: AsyncSession) -> "FakeSafetyStore":
        del session
        return FakeSafetyStore(self)

    def event(self, event_id: UUID) -> ModerationEvent:
        return next(event for event in self.events if event.id == event_id)

    def review(self, review_id: UUID) -> SafetyReview:
        return next(review for review in self.reviews if review.id == review_id)


class FakeSafetyStore:
    def __init__(self, world: SafetyWorld) -> None:
        self.world = world

    async def visible_users(self, ids: Iterable[UUID]) -> set[UUID]:
        return set(ids) & self.world.users

    async def visible_jobs(self, ids: Iterable[UUID]) -> set[UUID]:
        return set(ids) & self.world.jobs

    async def insert_events(self, events: Sequence[NewEvent]) -> None:
        self.world.events.extend(event_row(event, self.world.clock.now()) for event in events)

    async def insert_review(self, review: NewReview) -> None:
        self.world.reviews.append(review_row(review, self.world.clock.now()))

    async def review_page(self, filters: ReviewFilter, cursor: Cursor | None, limit: int) -> list[ReviewRow]:
        rows = [ReviewRow(review, self.world.event(review.event_id)) for review in self.world.reviews]
        rows = [
            row
            for row in rows
            if (filters.status is None or row.review.status == filters.status)
            and (filters.check_type is None or row.event.check_type == filters.check_type)
            and (filters.subject_type is None or row.review.subject_type == filters.subject_type)
            and (cursor is None or (row.review.created_at, row.review.id) < (cursor.created_at, cursor.id))
        ]
        rows.sort(key=lambda row: (row.review.created_at, row.review.id), reverse=True)
        return rows[: limit + 1]

    async def review(self, review_id: UUID, *, lock: bool = False) -> ReviewRow | None:
        del lock
        review = next((review for review in self.world.reviews if review.id == review_id), None)
        return ReviewRow(review, self.world.event(review.event_id)) if review is not None else None

    async def resolve(self, review_id: UUID, resolution: Resolution) -> bool:
        review = self.world.review(review_id)
        if review.status != "open":
            return False
        review.status = resolution.status
        review.reviewer_id = resolution.reviewer_id
        review.notes = resolution.notes
        review.resolved_at = resolution.resolved_at
        return True

    async def user_history(self, user_id: UUID, limit: int) -> list[ModerationEvent]:
        events = [event for event in self.world.events if event.user_id == user_id]
        return list(reversed(events))[:limit]

    async def user_flagged_count(self, user_id: UUID, since: datetime) -> int:
        return sum(
            1
            for event in self.world.events
            if event.user_id == user_id and event.decision != "allow" and event.created_at >= since
        )

    async def excluded(self, subject_type: str, ids: Iterable[UUID]) -> set[UUID]:
        wanted = set(ids)
        excluded: set[UUID] = set()
        for event in self.world.events:
            subject_id = event.subject_id
            if event.subject_type != subject_type or subject_id is None or subject_id not in wanted:
                continue
            unresolved = any(
                review.event_id == event.id and review.status in {"open", "rejected"} for review in self.world.reviews
            )
            if event.decision == "block" or (event.decision == "review" and unresolved):
                excluded.add(subject_id)
        return excluded

    async def check_counts(self, since: datetime) -> list[DecisionCount]:
        counts: dict[tuple[str, str], int] = {}
        for event in self.world.events:
            if event.created_at >= since:
                key = (event.check_type, event.decision)
                counts[key] = counts.get(key, 0) + 1
        return [DecisionCount(check, decision, count) for (check, decision), count in sorted(counts.items())]

    async def category_counts(self, since: datetime, limit: int) -> list[DecisionCount]:
        counts: dict[tuple[str, str], int] = {}
        for event in self.world.events:
            if event.created_at >= since and event.decision != "allow" and event.top_category is not None:
                key = (event.top_category, event.decision)
                counts[key] = counts.get(key, 0) + 1
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return [DecisionCount(category, decision, count) for (category, decision), count in ordered[:limit]]

    async def open_reviews(self) -> int:
        return sum(1 for review in self.world.reviews if review.status == "open")

    async def unavailable_events(self, since: datetime) -> int:
        return sum(
            1 for event in self.world.events if event.created_at >= since and event.reason_code == "safety_unavailable"
        )


@dataclass
class ScriptedInjectionRunner:
    classifier: FakeInjectionClassifier = field(default_factory=FakeInjectionClassifier)
    available: bool = True
    calls: list[tuple[str, tuple[str, ...]]] = field(default_factory=list[tuple[str, tuple[str, ...]]])

    async def score(self, model_id: str, windows: Sequence[str]) -> ScoredWindows | None:
        self.calls.append((model_id, tuple(windows)))
        if not self.available:
            return None
        return ScoredWindows(self.classifier.model_id, tuple(self.classifier.score(windows)))


@dataclass
class ScriptedJudge:
    verdict: bool | None = None
    calls: list[str] = field(default_factory=list[str])

    async def judge(self, subject: TextSubject, text: str) -> bool | None:
        del subject
        self.calls.append(text)
        return self.verdict


@dataclass
class RecordingSuspender:
    suspended: list[UUID] = field(default_factory=list[UUID])

    async def suspend(self, session: AsyncSession, user_id: UUID) -> bool:
        del session
        self.suspended.append(user_id)
        return True


@dataclass
class RecordingUsage:
    usages: list[CheckUsage] = field(default_factory=list[CheckUsage])

    async def record(self, session: AsyncSession, usage: CheckUsage) -> None:
        del session
        self.usages.append(usage)


@dataclass
class RecordingPublisher:
    events: list[DomainEvent] = field(default_factory=list[DomainEvent])

    def __call__(self, session: AsyncSession, event: DomainEvent) -> None:
        del session
        self.events.append(event)


@dataclass
class MemoryEvidenceWriter:
    objects: dict[str, bytes] = field(default_factory=dict[str, bytes])

    async def write(self, key: str, data: bytes, *, sha256: bytes, metadata: Mapping[str, str]) -> None:
        del sha256, metadata
        self.objects[key] = data


def legal_hold_key(review_id: UUID, sha256_hex: str) -> str:
    return f"legal-hold/{review_id}/{sha256_hex}"


class RecordingSpan:
    def __init__(self, tracer: "RecordingTracer", name: str) -> None:
        self._tracer = tracer
        self._name = name

    def set_output(self, summary: str) -> None:
        self._tracer.outputs.append((self._name, summary))

    def set_usage(self, usage: LlmUsage) -> None:
        del usage

    def fail(self, code: str) -> None:
        self._tracer.outputs.append((self._name, f"failed:{code}"))

    def end(self) -> None:
        self._tracer.ended += 1


@dataclass
class RecordingTracer:
    outputs: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    contexts: list[CallContext] = field(default_factory=list[CallContext])
    ended: int = 0

    def span(self, context: CallContext, name: str, summary: str) -> Span:
        del summary
        self.contexts.append(context)
        return RecordingSpan(self, name)


class StaticPolicySource:
    def __init__(self, policy: SafetyPolicy) -> None:
        self.current = policy

    async def policy(self) -> SafetyPolicy:
        return self.current


@dataclass
class SafetyHarness:
    world: SafetyWorld = field(default_factory=SafetyWorld)
    policy: StaticPolicySource = field(default_factory=lambda: StaticPolicySource(SafetyPolicy()))
    moderator: Moderator = field(default_factory=FakeModerator)
    injection: ScriptedInjectionRunner = field(default_factory=ScriptedInjectionRunner)
    child_safety: FakeChildSafetyScanner = field(default_factory=FakeChildSafetyScanner)
    malware: FakeMalwareScanner = field(default_factory=FakeMalwareScanner)
    judge: ScriptedJudge = field(default_factory=ScriptedJudge)
    writer: MemoryEvidenceWriter = field(default_factory=MemoryEvidenceWriter)
    suspender: RecordingSuspender = field(default_factory=RecordingSuspender)
    usage: RecordingUsage = field(default_factory=RecordingUsage)
    publisher: RecordingPublisher = field(default_factory=RecordingPublisher)
    tracer: RecordingTracer = field(default_factory=RecordingTracer)
    child_safety_configured: bool = True
    scanner_override: ChildSafetyScanner | None = None

    def deps(self) -> SafetyDeps:
        return SafetyDeps(
            transaction=fake_transaction,
            store=self.world.store,
            policy=self.policy,
            scanners=SafetyScanners(
                moderator=self.moderator,
                injection=self.injection,
                child_safety=self.scanner_override or self.child_safety,
                malware=self.malware,
                malware_provider="fake",
                judge=self.judge,
            ),
            vault=LegalHoldVault(self.writer, legal_hold_key),
            suspender=self.suspender,
            usage=self.usage,
            tracer=self.tracer,
            publish=self.publisher,
            clock=self.world.clock,
            child_safety_configured=self.child_safety_configured,
        )

    def service(self) -> SafetyService:
        return SafetyService(self.deps())


@dataclass
class AuditLog:
    events: list[AuditEvent] = field(default_factory=list[AuditEvent])

    async def __call__(self, session: AsyncSession, event: AuditEvent, context: AuditContext | None) -> UUID:
        del session, context
        self.events.append(event)
        return new_id()


@dataclass
class MemorySettings:
    values_by_key: dict[str, StoredSetting] = field(default_factory=dict[str, StoredSetting])
    updates: list[tuple[str, object, int, UUID]] = field(default_factory=list[tuple[str, object, int, UUID]])

    async def values(self, session: AsyncSession, keys: Sequence[str]) -> dict[str, StoredSetting]:
        del session
        return {key: value for key, value in self.values_by_key.items() if key in keys}

    async def update(self, session: AsyncSession, key: str, value: object, version: int, actor_id: UUID) -> int:
        del session
        current = self.values_by_key.get(key)
        current_version = current.version if current is not None else 1
        if version != current_version:
            raise ConflictError(code="setting_version_conflict")
        self.updates.append((key, value, version, actor_id))
        self.values_by_key[key] = StoredSetting(value, current_version + 1)
        return current_version + 1
