from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.modules.generation.repository import NewJob, NewStoryboard, SqlJobRepository


async def make_user(session: AsyncSession) -> UUID:
    user_id = new_id()
    await session.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": user_id})
    return user_id


async def make_job(repository: SqlJobRepository, user_id: UUID) -> UUID:
    job = await repository.insert(
        NewJob(
            id=new_id(),
            user_id=user_id,
            source="query",
            topic_id=None,
            parent_job_id=None,
            query="How do tides work?",
            options={},
            credits_estimated=0,
            credits_reserved=0,
            idempotency_key=None,
        )
    )
    return job.id


async def add_storyboard(repository: SqlJobRepository, job_id: UUID, content: dict[str, Any], version: int) -> None:
    stored = await repository.insert_storyboard(
        NewStoryboard(job_id=job_id, version=version, origin="planner", content=content)
    )
    assert stored is not None


async def test_storyboard_titles_never_return_another_users_job(rolled_back_session: AsyncSession) -> None:
    repository = SqlJobRepository(rolled_back_session)
    owner = await make_user(rolled_back_session)
    stranger = await make_user(rolled_back_session)
    foreign = await make_job(repository, owner)
    await add_storyboard(repository, foreign, {"title": "The owner's private title"}, 1)

    assert await repository.storyboard_titles(stranger, [foreign]) == {}
    assert await repository.storyboard_titles(owner, [foreign]) == {foreign: "The owner's private title"}


async def test_storyboard_titles_take_the_latest_version_of_owned_jobs_only(rolled_back_session: AsyncSession) -> None:
    repository = SqlJobRepository(rolled_back_session)
    user = await make_user(rolled_back_session)
    other = await make_user(rolled_back_session)
    titled = await make_job(repository, user)
    untitled = await make_job(repository, user)
    without_storyboard = await make_job(repository, user)
    foreign = await make_job(repository, other)
    await add_storyboard(repository, titled, {"title": "First draft"}, 1)
    await add_storyboard(repository, titled, {"title": "How tides work"}, 2)
    await add_storyboard(repository, untitled, {"scenes": []}, 1)
    await add_storyboard(repository, foreign, {"title": "Not yours"}, 1)

    titles = await repository.storyboard_titles(user, [titled, untitled, without_storyboard, foreign])

    assert titles == {titled: "How tides work"}
    assert await repository.storyboard_titles(user, []) == {}
