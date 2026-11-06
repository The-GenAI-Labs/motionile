from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Final, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.events import event_bus
from motionile.core.resources import Resources, build_resources
from motionile.core.storage.base import Storage
from motionile.modules.generation.checkpoints import PostgresCheckpointPurger
from motionile.modules.generation.feedback_repository import SqlFeedbackRepository
from motionile.modules.generation.models import JobFeedback
from motionile.modules.generation.ports import CheckpointPurger
from motionile.modules.generation.repository import SqlJobRepository
from motionile.modules.generation.user_texts import load_user_texts
from motionile.modules.media import job_work_prefix
from motionile.modules.memory import user_text_sources
from motionile.modules.safety import SafetyReviewResolved
from motionile.modules.users import export_registry, purge_registry

HOOK_NAME = "generation"
FEEDBACK_HOOK_NAME = "job_feedback"
REVIEW_SUBSCRIPTION_NAME: Final = "generation.resolve_held_job"
ADMISSION_HOLD_SUBJECTS: Final = frozenset({"query", "revision_instruction"})

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class HoldResolver(Protocol):
    async def resolve_hold(self, session: AsyncSession, job_id: UUID, review_id: UUID, *, approved: bool) -> bool: ...


def held_job_of(event: SafetyReviewResolved) -> UUID | None:
    if event.job_id is not None:
        return event.job_id
    if event.subject_type in ADMISSION_HOLD_SUBJECTS:
        return event.subject_id
    return None


async def resolve_review(transaction: Transaction, resolver: HoldResolver, event: SafetyReviewResolved) -> bool:
    job_id = held_job_of(event)
    if job_id is None:
        return False
    async with transaction() as session:
        return await resolver.resolve_hold(session, job_id, event.review_id, approved=event.approved)


async def resolve_held_job(event: SafetyReviewResolved) -> None:
    from motionile.modules.generation.factory import generation_service_for  # noqa: PLC0415

    resources = build_resources(get_settings(), application_name="motionile-generation-review")
    try:
        await resolve_review(resources.database.transaction, generation_service_for(resources), event)
    finally:
        await resources.aclose()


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
    event_bus.subscribe(SafetyReviewResolved, resolve_held_job, name=REVIEW_SUBSCRIPTION_NAME, run_as_task=True)
