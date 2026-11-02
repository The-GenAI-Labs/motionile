from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.core.tasks.registry import Queue, defer_after_commit, task
from motionile.modules.memory.factory import build_embeddings, build_proposer
from motionile.modules.memory.proposals import ProposalOrigin


@task(name="memory.embed", queue=Queue.DEFAULT)
async def embed_memory(user_id: str, memory_id: str) -> None:
    resources = build_resources(get_settings(), application_name="motionile-memory-embed")
    try:
        await build_embeddings(resources).embed_memory(UUID(user_id), UUID(memory_id))
    finally:
        await resources.aclose()


@task(name="memory.propose_from_job", queue=Queue.DEFAULT)
async def propose_from_job(job_id: str) -> None:
    resources = build_resources(get_settings(), application_name="motionile-memory-propose")
    try:
        await build_proposer(resources).propose(UUID(job_id), ProposalOrigin.JOB)
    finally:
        await resources.aclose()


@task(name="memory.propose_from_feedback", queue=Queue.DEFAULT)
async def propose_from_feedback(job_id: str) -> None:
    resources = build_resources(get_settings(), application_name="motionile-memory-propose")
    try:
        await build_proposer(resources).propose(UUID(job_id), ProposalOrigin.FEEDBACK)
    finally:
        await resources.aclose()


def defer_embed(session: AsyncSession, user_id: UUID, memory_id: UUID) -> None:
    defer_after_commit(
        session, embed_memory, lock=f"memory.embed:{memory_id}", user_id=str(user_id), memory_id=str(memory_id)
    )


def defer_propose_from_job(session: AsyncSession, job_id: UUID) -> None:
    defer_after_commit(session, propose_from_job, lock=f"memory.propose:job:{job_id}", job_id=str(job_id))


def defer_propose_from_feedback(session: AsyncSession, job_id: UUID) -> None:
    defer_after_commit(session, propose_from_feedback, lock=f"memory.propose:feedback:{job_id}", job_id=str(job_id))
