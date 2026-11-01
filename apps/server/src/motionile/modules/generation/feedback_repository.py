from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.modules.generation.models import JobFeedback
from motionile.modules.generation.repository import FRESH_ROWS


@dataclass(frozen=True, slots=True)
class NewFeedback:
    job_id: UUID
    user_id: UUID
    rating: int
    tags: list[str]
    comment: str | None


class FeedbackStore(Protocol):
    async def get(self, user_id: UUID, job_id: UUID) -> JobFeedback | None: ...

    async def upsert(self, row: NewFeedback) -> JobFeedback: ...

    async def all_of(self, user_id: UUID) -> list[JobFeedback]: ...

    async def delete_all(self, user_id: UUID) -> int: ...


class SqlFeedbackRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: UUID, job_id: UUID) -> JobFeedback | None:
        statement = (
            select(JobFeedback)
            .where(JobFeedback.job_id == job_id, JobFeedback.user_id == user_id)
            .execution_options(**FRESH_ROWS)
        )
        return await self.session.scalar(statement)

    async def upsert(self, row: NewFeedback) -> JobFeedback:
        values = {"rating": row.rating, "tags": row.tags, "comment": row.comment}
        statement = (
            insert(JobFeedback)
            .values(id=new_id(), job_id=row.job_id, user_id=row.user_id, **values)
            .on_conflict_do_update(
                index_elements=[JobFeedback.job_id, JobFeedback.user_id],
                set_={**values, "updated_at": func.now()},
            )
            .returning(JobFeedback)
            .execution_options(**FRESH_ROWS)
        )
        saved = await self.session.scalar(statement)
        if saved is None:
            raise LookupError("the feedback was not saved")
        return saved

    async def all_of(self, user_id: UUID) -> list[JobFeedback]:
        statement = (
            select(JobFeedback)
            .where(JobFeedback.user_id == user_id)
            .order_by(JobFeedback.created_at, JobFeedback.id)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self.session.scalars(statement))

    async def delete_all(self, user_id: UUID) -> int:
        deleted = await self.session.execute(
            delete(JobFeedback).where(JobFeedback.user_id == user_id).returning(JobFeedback.id)
        )
        return len(deleted.all())
