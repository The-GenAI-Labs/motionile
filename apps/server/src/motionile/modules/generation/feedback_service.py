from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.job_options import JobStatus
from motionile.modules.generation.exceptions import FeedbackNotAllowedError, FeedbackNotFoundError, JobNotFoundError
from motionile.modules.generation.feedback_repository import FeedbackStore, NewFeedback, SqlFeedbackRepository
from motionile.modules.generation.feedback_schemas import FeedbackRequest
from motionile.modules.generation.models import Job
from motionile.modules.generation.ports import EditGuard
from motionile.modules.generation.repository import JobStore, SqlJobRepository
from motionile.modules.generation.schemas import FeedbackView
from motionile.modules.generation.service import require_allowed
from motionile.modules.generation.views import feedback_view

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type JobStoreFactory = Callable[[AsyncSession], JobStore]
type FeedbackFactory = Callable[[AsyncSession], FeedbackStore]
type ProposeFromFeedback = Callable[[AsyncSession, UUID, UUID, str], Awaitable[bool]]


@dataclass(frozen=True, slots=True)
class FeedbackDeps:
    transaction: Transaction
    edit_guard: EditGuard
    propose: ProposeFromFeedback
    job_factory: JobStoreFactory = SqlJobRepository
    feedback_factory: FeedbackFactory = SqlFeedbackRepository


class FeedbackService:
    def __init__(self, deps: FeedbackDeps) -> None:
        self._deps = deps

    async def submit(self, user_id: UUID, job_id: UUID, request: FeedbackRequest) -> FeedbackView:
        async with self._deps.transaction() as session:
            await self._completed(session, user_id, job_id)
        if request.comment is not None:
            require_allowed(await self._deps.edit_guard.check_instructions(user_id, job_id, request.comment))
        async with self._deps.transaction() as session:
            await self._completed(session, user_id, job_id)
            saved = await self._deps.feedback_factory(session).upsert(
                NewFeedback(
                    job_id=job_id,
                    user_id=user_id,
                    rating=request.rating,
                    tags=[tag.value for tag in request.tags],
                    comment=request.comment,
                )
            )
            if request.comment is not None:
                await self._deps.propose(session, user_id, job_id, request.comment)
            return feedback_view(saved)

    async def get(self, user_id: UUID, job_id: UUID) -> FeedbackView:
        async with self._deps.transaction() as session:
            if await self._deps.job_factory(session).get_owned(user_id, job_id) is None:
                raise JobNotFoundError
            found = await self._deps.feedback_factory(session).get(user_id, job_id)
            if found is None:
                raise FeedbackNotFoundError
            return feedback_view(found)

    async def _completed(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> Job:
        job = await self._deps.job_factory(session).get_owned(user_id, job_id)
        if job is None:
            raise JobNotFoundError
        if job.status != JobStatus.COMPLETED.value:
            raise FeedbackNotAllowedError
        return job
