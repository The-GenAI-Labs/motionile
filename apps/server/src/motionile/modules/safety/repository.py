from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import Uuid, and_, column, exists, func, or_, select, table, update
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.pagination import Cursor, keyset_page
from motionile.engine.safety import UNAVAILABLE_REASON
from motionile.modules.safety.models import ModerationEvent, SafetyReview

USERS: Final = table("users", column("id", Uuid))
JOBS: Final = table("jobs", column("id", Uuid))
FLAGGED_DECISIONS: Final = ("review", "block")


@dataclass(frozen=True, slots=True)
class NewEvent:
    id: UUID
    user_id: UUID | None
    job_id: UUID | None
    subject_type: str
    subject_id: UUID | None
    check_type: str
    provider: str
    model: str | None
    decision: str
    reason_code: str | None
    top_category: str | None
    content_sha256: bytes
    latency_ms: int
    category_scores: dict[str, float] = field(default_factory=dict[str, float])
    excerpt: str | None = None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class NewReview:
    id: UUID
    event_id: UUID
    user_id: UUID | None
    job_id: UUID | None
    subject_type: str
    subject_id: UUID | None
    is_restricted: bool = False
    legal_hold_until: datetime | None = None


@dataclass(frozen=True, slots=True)
class ReviewFilter:
    status: str | None = None
    check_type: str | None = None
    subject_type: str | None = None


@dataclass(frozen=True, slots=True)
class Resolution:
    status: str
    reviewer_id: UUID | None
    notes: str | None
    resolved_at: datetime


@dataclass(frozen=True, slots=True)
class ReviewRow:
    review: SafetyReview
    event: ModerationEvent


@dataclass(frozen=True, slots=True)
class DecisionCount:
    key: str
    decision: str
    count: int


class SqlSafetyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def visible_users(self, ids: Iterable[UUID]) -> set[UUID]:
        wanted = set(ids)
        if not wanted:
            return set()
        rows = await self.session.scalars(select(USERS.c.id).where(USERS.c.id.in_(wanted)))
        return set(rows)

    async def visible_jobs(self, ids: Iterable[UUID]) -> set[UUID]:
        wanted = set(ids)
        if not wanted:
            return set()
        rows = await self.session.scalars(select(JOBS.c.id).where(JOBS.c.id.in_(wanted)))
        return set(rows)

    async def insert_events(self, events: Sequence[NewEvent]) -> None:
        self.session.add_all(
            ModerationEvent(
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
            )
            for event in events
        )
        await self.session.flush()

    async def insert_review(self, review: NewReview) -> None:
        self.session.add(
            SafetyReview(
                id=review.id,
                event_id=review.event_id,
                user_id=review.user_id,
                job_id=review.job_id,
                subject_type=review.subject_type,
                subject_id=review.subject_id,
                is_restricted=review.is_restricted,
                legal_hold_until=review.legal_hold_until,
            )
        )
        await self.session.flush()

    async def review_page(self, filters: ReviewFilter, cursor: Cursor | None, limit: int) -> list[ReviewRow]:
        statement = select(SafetyReview, ModerationEvent).join(
            ModerationEvent, ModerationEvent.id == SafetyReview.event_id
        )
        if filters.status is not None:
            statement = statement.where(SafetyReview.status == filters.status)
        if filters.check_type is not None:
            statement = statement.where(ModerationEvent.check_type == filters.check_type)
        if filters.subject_type is not None:
            statement = statement.where(SafetyReview.subject_type == filters.subject_type)
        statement = keyset_page(
            statement, created_at=SafetyReview.created_at, id_=SafetyReview.id, cursor=cursor, limit=limit
        )
        return [ReviewRow(review, event) for review, event in await self.session.execute(statement)]

    async def review(self, review_id: UUID, *, lock: bool = False) -> ReviewRow | None:
        statement = (
            select(SafetyReview, ModerationEvent)
            .join(ModerationEvent, ModerationEvent.id == SafetyReview.event_id)
            .where(SafetyReview.id == review_id)
        )
        if lock:
            statement = statement.with_for_update(of=SafetyReview)
        row = (await self.session.execute(statement)).first()
        return ReviewRow(row[0], row[1]) if row is not None else None

    async def resolve(self, review_id: UUID, resolution: Resolution) -> bool:
        statement = (
            update(SafetyReview)
            .where(SafetyReview.id == review_id, SafetyReview.status == "open")
            .values(
                status=resolution.status,
                reviewer_id=resolution.reviewer_id,
                notes=resolution.notes,
                resolved_at=resolution.resolved_at,
                updated_at=func.now(),
            )
            .returning(SafetyReview.id)
        )
        return (await self.session.scalar(statement)) is not None

    async def user_history(self, user_id: UUID, limit: int) -> list[ModerationEvent]:
        statement = (
            select(ModerationEvent)
            .where(ModerationEvent.user_id == user_id)
            .order_by(ModerationEvent.created_at.desc(), ModerationEvent.id.desc())
            .limit(limit)
        )
        return list(await self.session.scalars(statement))

    async def user_flagged_count(self, user_id: UUID, since: datetime) -> int:
        statement = select(func.count()).where(
            ModerationEvent.user_id == user_id,
            ModerationEvent.decision.in_(FLAGGED_DECISIONS),
            ModerationEvent.created_at >= since,
        )
        return int(await self.session.scalar(statement) or 0)

    async def excluded(self, subject_type: str, ids: Iterable[UUID]) -> set[UUID]:
        wanted = set(ids)
        if not wanted:
            return set()
        unresolved = exists().where(
            SafetyReview.event_id == ModerationEvent.id, SafetyReview.status.in_(("open", "rejected"))
        )
        statement = select(ModerationEvent.subject_id).where(
            ModerationEvent.subject_type == subject_type,
            ModerationEvent.subject_id.in_(wanted),
            or_(ModerationEvent.decision == "block", and_(ModerationEvent.decision == "review", unresolved)),
        )
        return {subject_id for subject_id in await self.session.scalars(statement) if subject_id is not None}

    async def has_legal_hold(self, user_id: UUID, now: datetime) -> bool:
        statement = select(exists().where(SafetyReview.user_id == user_id, SafetyReview.legal_hold_until > now))
        return bool(await self.session.scalar(statement))

    async def check_counts(self, since: datetime) -> list[DecisionCount]:
        statement = (
            select(ModerationEvent.check_type, ModerationEvent.decision, func.count())
            .where(ModerationEvent.created_at >= since)
            .group_by(ModerationEvent.check_type, ModerationEvent.decision)
            .order_by(ModerationEvent.check_type, ModerationEvent.decision)
        )
        return [
            DecisionCount(key, decision, int(count)) for key, decision, count in await self.session.execute(statement)
        ]

    async def category_counts(self, since: datetime, limit: int) -> list[DecisionCount]:
        total = func.count()
        statement = (
            select(ModerationEvent.top_category, ModerationEvent.decision, total)
            .where(
                ModerationEvent.created_at >= since,
                ModerationEvent.decision.in_(FLAGGED_DECISIONS),
                ModerationEvent.top_category.is_not(None),
            )
            .group_by(ModerationEvent.top_category, ModerationEvent.decision)
            .order_by(total.desc(), ModerationEvent.top_category)
            .limit(limit)
        )
        return [
            DecisionCount(category, decision, int(count))
            for category, decision, count in await self.session.execute(statement)
            if category is not None
        ]

    async def open_reviews(self) -> int:
        return int(await self.session.scalar(select(func.count()).where(SafetyReview.status == "open")) or 0)

    async def unavailable_events(self, since: datetime) -> int:
        statement = select(func.count()).where(
            ModerationEvent.created_at >= since, ModerationEvent.reason_code == UNAVAILABLE_REASON
        )
        return int(await self.session.scalar(statement) or 0)
