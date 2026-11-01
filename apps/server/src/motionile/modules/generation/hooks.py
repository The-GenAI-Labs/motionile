from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.core.storage.base import Storage
from motionile.modules.generation.checkpoints import PostgresCheckpointPurger
from motionile.modules.generation.feedback_repository import SqlFeedbackRepository
from motionile.modules.generation.models import JobFeedback
from motionile.modules.generation.ports import CheckpointPurger
from motionile.modules.generation.repository import SqlJobRepository
from motionile.modules.generation.user_texts import load_user_texts
from motionile.modules.media import job_work_prefix
from motionile.modules.memory import user_text_sources
from motionile.modules.users import export_registry, purge_registry

HOOK_NAME = "generation"
FEEDBACK_HOOK_NAME = "job_feedback"


class JobIds(Protocol):
    async def ids_of(self, user_id: UUID) -> list[UUID]: ...


async def purge_jobs(user_id: UUID, jobs: JobIds, checkpoints: CheckpointPurger, storage: Storage) -> None:
    job_ids = await jobs.ids_of(user_id)
    await checkpoints.purge(job_ids)
    for job_id in job_ids:
        await storage.delete_prefix(job_work_prefix(job_id))


async def purge_user_jobs(resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    await purge_jobs(
        user_id, SqlJobRepository(session), PostgresCheckpointPurger(resources.settings), resources.storage
    )


def feedback_record(feedback: JobFeedback) -> dict[str, object]:
    return {
        "job_id": str(feedback.job_id),
        "rating": feedback.rating,
        "tags": list(feedback.tags),
        "comment": feedback.comment,
        "created_at": feedback.created_at.isoformat(),
        "updated_at": feedback.updated_at.isoformat(),
    }


async def export_user_feedback(session: AsyncSession, user_id: UUID) -> object:
    return [feedback_record(item) for item in await SqlFeedbackRepository(session).all_of(user_id)]


async def purge_user_feedback(resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    del resources
    await SqlFeedbackRepository(session).delete_all(user_id)


def register_hooks() -> None:
    purge_registry.register(HOOK_NAME, purge_user_jobs)
    purge_registry.register(FEEDBACK_HOOK_NAME, purge_user_feedback)
    export_registry.register(FEEDBACK_HOOK_NAME, export_user_feedback)
    user_text_sources.register(HOOK_NAME, load_user_texts)
