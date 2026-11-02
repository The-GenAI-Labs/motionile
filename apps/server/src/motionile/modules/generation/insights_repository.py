from dataclasses import dataclass
from datetime import date, datetime
from typing import Final, Protocol
from uuid import UUID

from sqlalchemy import ColumnElement, Date, Integer, cast, distinct, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.job_options import JobStatus
from motionile.modules.credits import UsageRecord
from motionile.modules.generation.context_repository import CONTEXT_READY, SEARCH_STAGE, WEB_SEARCHED_KEY
from motionile.modules.generation.models import Job, JobEvent, JobFeedback, JobMemory, JobSkill
from motionile.modules.generation.models import JobSource as JobSourceRow
from motionile.modules.skills import Skill, SkillVersion

RECENT_COMMENT_LIMIT: Final = 20
LIBRARY_KINDS: Final = ("url", "document")
WEB_KIND: Final = "web"
PINNED: Final = "pinned"


@dataclass(frozen=True, slots=True)
class ContextTotals:
    completed_jobs: int
    jobs_with_memories: int
    memories_used: int
    jobs_with_library_sources: int
    library_sources_used: int
    jobs_with_web_search: int
    web_pages_used: int
    web_search_calls: int
    web_search_cost_micros_usd: int
    jobs_with_user_skills: int
    pinned_skill_uses: int
    preview_jobs: int


@dataclass(frozen=True, slots=True)
class FeedbackTotals:
    distribution: dict[int, int]
    tags: dict[str, int]
    days: list[tuple[date, int, float | None]]


@dataclass(frozen=True, slots=True)
class CommentRow:
    job_id: UUID
    rating: int
    tags: list[str]
    comment: str
    created_at: datetime


class InsightsStore(Protocol):
    async def context_totals(self, start: datetime, end: datetime) -> ContextTotals: ...

    async def feedback_totals(self, start: datetime, end: datetime) -> FeedbackTotals: ...

    async def recent_comments(self, start: datetime, end: datetime, limit: int) -> list[CommentRow]: ...


def completed_between(start: datetime, end: datetime) -> list[ColumnElement[bool]]:
    return [Job.status == JobStatus.COMPLETED.value, Job.completed_at >= start, Job.completed_at < end]


class SqlInsightsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def context_totals(self, start: datetime, end: datetime) -> ContextTotals:
        window = completed_between(start, end)
        completed = await self.session.scalar(select(func.count()).select_from(Job).where(*window))
        memories = (
            await self.session.execute(
                select(func.count(distinct(JobMemory.job_id)), func.count())
                .select_from(JobMemory)
                .join(Job, Job.id == JobMemory.job_id)
                .where(*window)
            )
        ).one()
        library = (
            await self.session.execute(
                select(func.count(distinct(JobSourceRow.job_id)), func.count())
                .select_from(JobSourceRow)
                .join(Job, Job.id == JobSourceRow.job_id)
                .where(*window, JobSourceRow.kind.in_(LIBRARY_KINDS))
            )
        ).one()
        web_pages = await self.session.scalar(
            select(func.count())
            .select_from(JobSourceRow)
            .join(Job, Job.id == JobSourceRow.job_id)
            .where(*window, JobSourceRow.kind == WEB_KIND)
        )
        searched = await self.session.scalar(
            select(func.count(distinct(JobEvent.job_id)))
            .select_from(JobEvent)
            .join(Job, Job.id == JobEvent.job_id)
            .where(
                *window,
                JobEvent.type == CONTEXT_READY,
                func.jsonb_extract_path_text(JobEvent.payload, WEB_SEARCHED_KEY) == "true",
            )
        )
        calls = (
            await self.session.execute(
                select(func.count(), func.coalesce(func.sum(UsageRecord.cost_micros_usd), 0)).where(
                    UsageRecord.stage == SEARCH_STAGE, UsageRecord.created_at >= start, UsageRecord.created_at < end
                )
            )
        ).one()
        skills = (
            await self.session.execute(
                select(
                    func.count(distinct(JobSkill.job_id)),
                    func.count().filter(JobSkill.selection == PINNED),
                )
                .select_from(JobSkill)
                .join(Job, Job.id == JobSkill.job_id)
                .join(SkillVersion, SkillVersion.id == JobSkill.skill_version_id)
                .join(Skill, Skill.id == SkillVersion.skill_id)
                .where(*window, Skill.owner_user_id.is_not(None))
            )
        ).one()
        previews = await self.session.scalar(
            select(func.count()).select_from(Job).where(*window, Job.options["preview"].astext == "true")
        )
        return ContextTotals(
            completed_jobs=int(completed or 0),
            jobs_with_memories=int(memories[0]),
            memories_used=int(memories[1]),
            jobs_with_library_sources=int(library[0]),
            library_sources_used=int(library[1]),
            jobs_with_web_search=int(searched or 0),
            web_pages_used=int(web_pages or 0),
            web_search_calls=int(calls[0]),
            web_search_cost_micros_usd=int(calls[1]),
            jobs_with_user_skills=int(skills[0]),
            pinned_skill_uses=int(skills[1]),
            preview_jobs=int(previews or 0),
        )

    async def feedback_totals(self, start: datetime, end: datetime) -> FeedbackTotals:
        window = [JobFeedback.created_at >= start, JobFeedback.created_at < end]
        ratings = await self.session.execute(
            select(JobFeedback.rating, func.count()).where(*window).group_by(JobFeedback.rating)
        )
        unnested = func.unnest(JobFeedback.tags).table_valued("tag").render_derived(name="unnested").lateral()
        tags = await self.session.execute(
            select(unnested.c.tag, func.count())
            .select_from(JobFeedback)
            .join(unnested, true())
            .where(*window)
            .group_by(unnested.c.tag)
            .order_by(func.count().desc(), unnested.c.tag)
        )
        day = cast(func.timezone("UTC", JobFeedback.created_at), Date)
        days = await self.session.execute(
            select(day, func.count(), func.avg(cast(JobFeedback.rating, Integer)))
            .where(*window)
            .group_by(day)
            .order_by(day)
        )
        return FeedbackTotals(
            distribution={int(rating): int(count) for rating, count in ratings.all()},
            tags={str(name): int(count) for name, count in tags.all()},
            days=[
                (found, int(count), float(average) if average is not None else None)
                for found, count, average in days.all()
            ],
        )

    async def recent_comments(self, start: datetime, end: datetime, limit: int) -> list[CommentRow]:
        statement = (
            select(JobFeedback)
            .where(JobFeedback.created_at >= start, JobFeedback.created_at < end, JobFeedback.comment.is_not(None))
            .order_by(JobFeedback.created_at.desc(), JobFeedback.id.desc())
            .limit(limit)
        )
        return [
            CommentRow(row.job_id, row.rating, list(row.tags), row.comment, row.created_at)
            for row in await self.session.scalars(statement)
            if row.comment is not None
        ]
