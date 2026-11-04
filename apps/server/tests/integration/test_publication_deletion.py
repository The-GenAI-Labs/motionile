from collections.abc import Iterator
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.settings import make_settings
from tests.integration.test_generation_schema import make_job as make_job_row
from tests.integration.test_media_schema import make_render, make_rendition, make_user
from tests.integration.test_publications_repository import (
    World,
    make_account,
    make_job,
    make_spec,
    new_publication,
    new_target,
)
from tests.integration.test_publications_repository import (
    make_user as make_owner,
)
from tests.integration.test_publishing_schema import insert_spec, make_publication, make_target
from tests.integration.test_publishing_schema import make_account as make_account_row

from motionile.core.clock import SystemClock
from motionile.core.config import PSYCOPG_SCHEME, with_driver
from motionile.modules.credits import CreditsService, GrantCommand
from motionile.modules.publishing.captions_llm import post_tokens_used
from motionile.modules.publishing.checkpoints import CreditSplit
from motionile.modules.publishing.domain import PublicationStatus
from motionile.modules.publishing.exceptions import JobHasActivePublicationError
from motionile.modules.publishing.job_hooks import PublishingJobDeletion
from motionile.modules.publishing.publication_repository import SqlPublicationRepository
from motionile.modules.publishing.target_credits import TargetCredits


@pytest.fixture
async def world(rolled_back_session: AsyncSession) -> World:
    repository = SqlPublicationRepository(rolled_back_session)
    await make_spec(repository)
    owner = await make_owner(rolled_back_session)
    job = await make_job(rolled_back_session, owner)
    return World(repository, owner, job, await make_account(repository, owner))


@pytest.fixture
def connection(migrated_database_url: str) -> Iterator[Connection]:
    engine = create_engine(with_driver(migrated_database_url, PSYCOPG_SCHEME))
    with engine.connect() as opened:
        transaction = opened.begin()
        yield opened
        transaction.rollback()
    engine.dispose()


def delete_render_and_check(connection: Connection, render_id: UUID) -> None:
    connection.execute(text("DELETE FROM renders WHERE id = :id"), {"id": render_id})
    connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))


def test_a_render_cannot_be_deleted_while_a_target_points_at_its_rendition_and_can_once_publications_are_gone(
    connection: Connection,
) -> None:
    user_id = make_user(connection)
    platform = insert_spec(connection)
    render_id = make_render(connection, user_id)
    rendition_id = make_rendition(connection, render_id, aspect="9:16", width=1080, height=1920)
    job_id = make_job_row(connection, user_id, render_id=render_id)
    account_id = make_account_row(connection, user_id, platform)
    publication_id = make_publication(connection, user_id, job_id)
    make_target(connection, publication_id, account_id, platform, rendition_id=rendition_id)

    savepoint = connection.begin_nested()
    with pytest.raises(IntegrityError):
        delete_render_and_check(connection, render_id)
    savepoint.rollback()
    connection.execute(text("DELETE FROM publications WHERE job_id = :id"), {"id": job_id})
    connection.execute(text("DELETE FROM renders WHERE id = :id"), {"id": render_id})

    remaining = connection.execute(text("SELECT count(*) FROM publication_targets")).scalar_one()
    assert remaining == 0


async def reserved_of(session: AsyncSession, user_id: UUID) -> int:
    value = await session.scalar(text("SELECT reserved FROM credit_wallets WHERE user_id = :u"), {"u": user_id})
    return int(value or 0)


async def test_cleanup_releases_reservations_and_deletes_the_publications_of_the_job(
    world: World, rolled_back_session: AsyncSession
) -> None:
    clock = SystemClock()
    ledger = CreditsService(clock, make_settings().billing)
    wallet = TargetCredits(ledger, clock)
    await ledger.grant(rolled_back_session, GrantCommand(world.owner, 50, "promo", f"fund:{world.owner}"))
    publication = new_publication(world.owner, world.job, status="failed", completed_at=clock.now())
    target = new_target(publication.id, world.account.id, status="unknown", unknown_since=clock.now())
    await world.repository.add_publication(publication, [target])
    hold = await wallet.hold(rolled_back_session, world.owner, target.id, {}, CreditSplit(4), timedelta(days=3))
    assert hold.reservation_id is not None
    assert await reserved_of(rolled_back_session, world.owner) == 4
    hook = PublishingJobDeletion(SqlPublicationRepository, lambda: wallet)

    await hook.check(rolled_back_session, world.owner, world.job)
    await hook.cleanup(rolled_back_session, world.owner, world.job)

    assert await reserved_of(rolled_back_session, world.owner) == 0
    assert await world.repository.publications_of_job(world.owner, world.job) == []
    assert await world.repository.get_target(world.owner, target.id) is None


async def test_deleting_a_job_is_refused_while_a_publication_is_scheduled_or_publishing(
    world: World, rolled_back_session: AsyncSession
) -> None:
    clock = SystemClock()
    wallet = TargetCredits(CreditsService(clock, make_settings().billing), clock)
    hook = PublishingJobDeletion(SqlPublicationRepository, lambda: wallet)
    scheduled = new_publication(
        world.owner, world.job, status="scheduled", scheduled_at=clock.now() + timedelta(days=1)
    )
    await world.repository.add_publication(scheduled, [new_target(scheduled.id, world.account.id)])

    with pytest.raises(JobHasActivePublicationError):
        await hook.check(rolled_back_session, world.owner, world.job)
    await world.repository.update_publication(
        world.owner, scheduled.id, {PublicationStatus.SCHEDULED}, {"status": "cancelled", "cancelled_at": clock.now()}
    )

    await hook.check(rolled_back_session, world.owner, world.job)


async def test_post_tokens_used_sums_only_the_post_usage_of_the_job(
    world: World, rolled_back_session: AsyncSession
) -> None:
    for key, tokens in (("post:a", 100), ("post:b", 50), ("job:c", 900)):
        await rolled_back_session.execute(
            text(
                "INSERT INTO usage_records (id, user_id, job_id, stage, provider, input_tokens, output_tokens, "
                "idempotency_key) VALUES (:id, :user, :job, 'caption_generate', 'anthropic', :input, 10, :key)"
            ),
            {"id": uuid4(), "user": world.owner, "job": world.job, "input": tokens, "key": key},
        )

    assert await post_tokens_used(rolled_back_session, world.job) == 100 + 10 + 50 + 10
    assert await post_tokens_used(rolled_back_session, uuid4()) == 0
