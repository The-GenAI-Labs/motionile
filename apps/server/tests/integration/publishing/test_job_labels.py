from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.engine.provenance import AiDisclosure
from motionile.modules.publishing.exceptions import PublicationJobNotFoundError
from motionile.modules.publishing.job_catalog import SqlJobLabels


async def make_user(session: AsyncSession) -> UUID:
    user_id = new_id()
    await session.execute(text("INSERT INTO users (id, name, status) VALUES (:id, 'Test', 'active')"), {"id": user_id})
    return user_id


async def make_job(session: AsyncSession, user_id: UUID, disclosure: str | None) -> UUID:
    job_id = new_id()
    await session.execute(
        text(
            "INSERT INTO jobs (id, user_id, source, query, status, completed_at, ai_disclosure) "
            "VALUES (:id, :user_id, 'query', 'How tides work', 'completed', now(), :disclosure)"
        ),
        {"id": job_id, "user_id": user_id, "disclosure": disclosure},
    )
    return job_id


async def test_the_stored_disclosure_is_read_for_the_owner(rolled_back_session: AsyncSession) -> None:
    session = rolled_back_session
    owner = await make_user(session)
    job_id = await make_job(session, owner, "realistic_synthetic")

    labels = await SqlJobLabels(session).labels(owner, job_id)

    assert labels.ai_disclosure is AiDisclosure.REALISTIC_SYNTHETIC
    assert labels.brand_profile_id is None


async def test_a_legacy_job_without_a_disclosure_reads_as_ai_assisted(rolled_back_session: AsyncSession) -> None:
    session = rolled_back_session
    owner = await make_user(session)
    job_id = await make_job(session, owner, None)

    labels = await SqlJobLabels(session).labels(owner, job_id)

    assert labels.ai_disclosure is AiDisclosure.AI_ASSISTED


async def test_another_users_job_is_not_found(rolled_back_session: AsyncSession) -> None:
    session = rolled_back_session
    owner, other = await make_user(session), await make_user(session)
    job_id = await make_job(session, owner, "ai_assisted")

    with pytest.raises(PublicationJobNotFoundError):
        await SqlJobLabels(session).labels(other, job_id)
