from itertools import pairwise
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.job_options import JobOptions
from motionile.engine.ai.storyboard import Storyboard
from motionile.modules.generation.edits import changed_texts
from motionile.modules.generation.models import Job, JobFeedback
from motionile.modules.generation.models import Storyboard as StoryboardRow
from motionile.modules.generation.repository import FRESH_ROWS
from motionile.modules.memory import JobUserTexts, UserText

USER_WRITTEN_SOURCES: Final = frozenset({"query", "mcp"})
USER_ORIGIN: Final = "user"


async def edited_texts(session: AsyncSession, job_id: UUID) -> list[UserText]:
    statement = (
        select(StoryboardRow)
        .where(StoryboardRow.job_id == job_id)
        .order_by(StoryboardRow.version)
        .execution_options(**FRESH_ROWS)
    )
    rows = list(await session.scalars(statement))
    texts: list[UserText] = []
    for previous, row in pairwise(rows):
        if row.origin != USER_ORIGIN:
            continue
        edited = changed_texts(Storyboard.model_validate(previous.content), Storyboard.model_validate(row.content))
        texts.extend(UserText("storyboard_edit", text) for text in edited)
    return texts


async def load_user_texts(session: AsyncSession, job_id: UUID) -> JobUserTexts | None:
    job = await session.scalar(select(Job).where(Job.id == job_id).execution_options(**FRESH_ROWS))
    if job is None:
        return None
    items: list[UserText] = []
    if job.source in USER_WRITTEN_SOURCES:
        items.append(UserText("query", job.query))
    revision = JobOptions.model_validate(job.options).revision
    if revision is not None:
        items.append(UserText("revision", revision.instructions))
    items.extend(await edited_texts(session, job_id))
    comment = await session.scalar(
        select(JobFeedback.comment).where(
            JobFeedback.job_id == job_id, JobFeedback.user_id == job.user_id, JobFeedback.comment.is_not(None)
        )
    )
    if comment:
        items.append(UserText("feedback", comment))
    return JobUserTexts(user_id=job.user_id, items=items)
