from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.audit import record as record_audit
from motionile.modules.generation.admin_schemas import (
    AnalyticsQuery,
    ContextUsageView,
    FeedbackDayView,
    FeedbackOverviewView,
    RatingBucketView,
    RecentCommentView,
    TagCountView,
)
from motionile.modules.generation.analytics import ratio, resolve_range
from motionile.modules.generation.insights_repository import (
    RECENT_COMMENT_LIMIT,
    InsightsStore,
    SqlInsightsRepository,
)

type InsightsFactory = Callable[[AsyncSession], InsightsStore]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[UUID]]

FEEDBACK_LISTED_ACTION: Final = "feedback.admin_listed"
FEEDBACK_TARGET: Final = "job_feedback"

RATINGS = (1, 2, 3, 4, 5)
ROUNDING = 3


def window_of(start: date, end: date) -> tuple[datetime, datetime]:
    return datetime.combine(start, time.min, UTC), datetime.combine(end, time.min, UTC) + timedelta(days=1)


class InsightsService:
    def __init__(
        self,
        clock: Clock,
        store_factory: InsightsFactory = SqlInsightsRepository,
        audit: AuditRecorder = record_audit,
    ) -> None:
        self._clock = clock
        self._store_factory = store_factory
        self._audit = audit

    async def context_usage(self, session: AsyncSession, query: AnalyticsQuery) -> ContextUsageView:
        start, end = resolve_range(query.date_from, query.date_to, self._clock.now().date())
        lower, upper = window_of(start, end)
        totals = await self._store_factory(session).context_totals(lower, upper)
        jobs = totals.completed_jobs
        return ContextUsageView(
            date_from=start,
            date_to=end,
            completed_jobs=jobs,
            jobs_with_memories=totals.jobs_with_memories,
            memories_used=totals.memories_used,
            jobs_with_library_sources=totals.jobs_with_library_sources,
            library_sources_used=totals.library_sources_used,
            jobs_with_web_search=totals.jobs_with_web_search,
            web_pages_used=totals.web_pages_used,
            web_search_calls=totals.web_search_calls,
            web_search_cost_micros_usd=totals.web_search_cost_micros_usd,
            jobs_with_user_skills=totals.jobs_with_user_skills,
            pinned_skill_uses=totals.pinned_skill_uses,
            preview_jobs=totals.preview_jobs,
            memory_rate=ratio(totals.jobs_with_memories, jobs),
            library_source_rate=ratio(totals.jobs_with_library_sources, jobs),
            web_search_rate=ratio(totals.jobs_with_web_search, jobs),
            user_skill_rate=ratio(totals.jobs_with_user_skills, jobs),
        )

    async def feedback_overview(
        self, session: AsyncSession, admin_id: UUID, query: AnalyticsQuery, context: AuditContext | None = None
    ) -> FeedbackOverviewView:
        start, end = resolve_range(query.date_from, query.date_to, self._clock.now().date())
        lower, upper = window_of(start, end)
        store = self._store_factory(session)
        totals = await store.feedback_totals(lower, upper)
        comments = await store.recent_comments(lower, upper, RECENT_COMMENT_LIMIT)
        await self._audit(
            session,
            AuditEvent(
                action=FEEDBACK_LISTED_ACTION,
                actor_type=ActorType.ADMIN,
                actor_user_id=admin_id,
                target_type=FEEDBACK_TARGET,
                metadata={"dateFrom": start.isoformat(), "dateTo": end.isoformat(), "comments": len(comments)},
            ),
            context,
        )
        count = sum(totals.distribution.values())
        weighted = sum(rating * found for rating, found in totals.distribution.items())
        return FeedbackOverviewView(
            date_from=start,
            date_to=end,
            total=count,
            average_rating=round(weighted / count, ROUNDING) if count else None,
            distribution=[
                RatingBucketView(rating=rating, count=totals.distribution.get(rating, 0)) for rating in RATINGS
            ],
            tags=[TagCountView(tag=tag, count=found) for tag, found in totals.tags.items()],
            days=[
                FeedbackDayView(
                    day=day, count=found, average_rating=round(average, ROUNDING) if average is not None else None
                )
                for day, found, average in totals.days
            ],
            recent_comments=[
                RecentCommentView(
                    job_id=row.job_id, rating=row.rating, tags=row.tags, comment=row.comment, created_at=row.created_at
                )
                for row in comments
            ],
        )
