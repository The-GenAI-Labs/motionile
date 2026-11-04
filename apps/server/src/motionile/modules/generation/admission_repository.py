from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.job_options import JobStatus
from motionile.modules.credits import UsageRecord
from motionile.modules.generation.models import Job

RELEASED_STATUSES = (JobStatus.FAILED.value, JobStatus.CANCELLED.value)


@dataclass(frozen=True, slots=True)
class DailyUsage:
    jobs: int
    credits: int


@dataclass(frozen=True, slots=True)
class FastCreator:
    user_id: UUID
    jobs: int


class SqlAdmissionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def daily_usage(self, user_id: UUID, since: datetime) -> DailyUsage:
        reserved = func.coalesce(
            func.sum(Job.credits_estimated).filter(Job.status.not_in(RELEASED_STATUSES)),
            0,
        )
        statement = select(func.count(), reserved).where(Job.user_id == user_id, Job.created_at >= since)
        row = (await self.session.execute(statement)).one()
        return DailyUsage(jobs=int(row[0]), credits=int(row[1]))

    async def spend_since(self, since: datetime) -> int:
        statement = select(func.coalesce(func.sum(UsageRecord.cost_micros_usd), 0)).where(
            UsageRecord.created_at >= since
        )
        return int(await self.session.scalar(statement) or 0)

    async def fast_creators(self, since: datetime, threshold: int, limit: int) -> list[FastCreator]:
        count = func.count()
        statement = (
            select(Job.user_id, count)
            .where(Job.created_at >= since)
            .group_by(Job.user_id)
            .having(count > threshold)
            .order_by(count.desc(), Job.user_id)
            .limit(limit)
        )
        rows = await self.session.execute(statement)
        return [FastCreator(user_id=user_id, jobs=int(jobs)) for user_id, jobs in rows.tuples()]
