from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.modules.publishing import ConnectedAccount, Publication, PublicationTarget
from motionile.modules.publishing.domain import PublicationStatus, TargetStatus
from motionile.modules.publishing.publication_repository import SqlPublicationRepository

NOW = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)


async def make_user(session: AsyncSession) -> UUID:
    user_id = new_id()
    await session.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": user_id})
    return user_id


async def make_job(session: AsyncSession, user_id: UUID) -> UUID:
    job_id = new_id()
    await session.execute(
        text("INSERT INTO jobs (id, user_id, source, query) VALUES (:id, :user, 'query', 'How does TCP work?')"),
        {"id": job_id, "user": user_id},
    )
    return job_id


async def make_spec(repository: SqlPublicationRepository, platform: str = "youtube") -> None:
    await repository.insert_spec(
        {
            "platform": platform,
            "display_name": platform.title(),
            "kind": "oauth",
            "content_kind": "video",
            "aspects": ["16:9", "9:16"],
            "max_duration_ms": 120_000,
            "max_size_bytes": 1_000_000_000,
            "caption_max_chars": 5_000,
            "rate_limit_per_hour": 60,
            "metadata_": {"sourceUrls": ["https://example.com/docs"], "verifiedOn": "2026-11-03"},
        }
    )


async def make_account(
    repository: SqlPublicationRepository, user_id: UUID, external: str = "channel"
) -> ConnectedAccount:
    return await repository.add_account(
        ConnectedAccount(user_id=user_id, platform="youtube", external_account_id=external)
    )


def new_publication(user_id: UUID, job_id: UUID, **overrides: Any) -> Publication:
    return Publication(id=new_id(), user_id=user_id, job_id=job_id, **overrides)


def new_target(publication_id: UUID, account_id: UUID, **overrides: Any) -> PublicationTarget:
    values: dict[str, Any] = {
        "id": new_id(),
        "publication_id": publication_id,
        "connected_account_id": account_id,
        "platform": "youtube",
        "aspect": "16:9",
    }
    return PublicationTarget(**{**values, **overrides})


class World:
    def __init__(self, repository: SqlPublicationRepository, owner: UUID, job: UUID, account: ConnectedAccount) -> None:
        self.repository = repository
        self.owner = owner
        self.job = job
        self.account = account


@pytest.fixture
async def world(rolled_back_session: AsyncSession) -> World:
    repository = SqlPublicationRepository(rolled_back_session)
    await make_spec(repository)
    owner = await make_user(rolled_back_session)
    job = await make_job(rolled_back_session, owner)
    account = await make_account(repository, owner)
    return World(repository, owner, job, account)


async def stored(world: World, **publication: Any) -> tuple[Publication, PublicationTarget]:
    created = new_publication(world.owner, world.job, **publication)
    target = new_target(created.id, world.account.id)
    await world.repository.add_publication(created, [target])
    return created, target


async def test_a_publication_and_its_targets_are_stored_with_defaults(world: World) -> None:
    created, target = await stored(world)

    assert (created.status, created.timezone, created.created_at is not None) == ("draft", "UTC", True)
    assert (target.status, target.attempts, target.state, target.depends_on) == ("pending", 0, {}, [])
    assert [item.id for item in await world.repository.targets_of(world.owner, created.id)] == [target.id]


async def test_lookups_always_include_the_owner(world: World, rolled_back_session: AsyncSession) -> None:
    created, target = await stored(world)
    stranger = await make_user(rolled_back_session)

    assert await world.repository.get_publication(stranger, created.id) is None
    assert await world.repository.get_publication(world.owner, created.id, lock=True) is not None
    assert await world.repository.targets_of(stranger, created.id) == []
    assert await world.repository.get_target(stranger, target.id) is None
    assert await world.repository.get_target(world.owner, target.id, lock=True) is not None
    assert await world.repository.accounts_by_ids(stranger, [world.account.id]) == {}
    assert set(await world.repository.accounts_by_ids(world.owner, [world.account.id])) == {world.account.id}
    assert await world.repository.update_target(stranger, target.id, {TargetStatus.PENDING}, {"attempts": 9}) is None
    assert (
        await world.repository.update_publication(stranger, created.id, {PublicationStatus.DRAFT}, {"timezone": "x"})
        is None
    )


async def test_status_moves_are_conditional_on_the_current_status(world: World) -> None:
    created, target = await stored(world)

    refused = await world.repository.update_target(
        world.owner, target.id, {TargetStatus.UPLOADING}, {"status": "publishing"}
    )
    moved = await world.repository.update_target(
        world.owner,
        target.id,
        {TargetStatus.PENDING},
        {"status": "uploading", "attempts": 1, "state": {"upload": {"bytesSent": 5}}},
    )
    again = await world.repository.update_target(
        world.owner, target.id, {TargetStatus.PENDING}, {"status": "uploading", "attempts": 2}
    )
    publication = await world.repository.update_publication(
        world.owner,
        created.id,
        {PublicationStatus.DRAFT, PublicationStatus.SCHEDULED},
        {"status": "publishing", "started_at": NOW},
    )
    stale = await world.repository.update_publication(
        world.owner, created.id, {PublicationStatus.DRAFT}, {"status": "cancelled", "cancelled_at": NOW}
    )

    assert refused is None
    assert moved is not None
    assert (moved.status, moved.attempts, moved.state) == ("uploading", 1, {"upload": {"bytesSent": 5}})
    assert again is None
    assert publication is not None
    assert (publication.status, publication.started_at) == ("publishing", NOW)
    assert stale is None


async def test_due_scheduled_returns_only_publications_whose_time_has_come(world: World) -> None:
    due, _ = await stored(world, status="scheduled", scheduled_at=NOW - timedelta(minutes=1))
    await stored(world, status="scheduled", scheduled_at=NOW + timedelta(hours=1))
    await stored(world, status="draft", scheduled_at=NOW - timedelta(hours=1))

    found = await world.repository.due_scheduled(NOW, 10)

    assert [(item.user_id, item.publication_id) for item in found] == [(world.owner, due.id)]


async def test_stalled_targets_cover_silent_workers_lost_retries_and_unreconciled_unknowns(world: World) -> None:
    _, silent = await stored(world, status="publishing", started_at=NOW)
    await world.repository.update_target(
        world.owner,
        silent.id,
        {TargetStatus.PENDING},
        {"status": "uploading", "last_attempt_at": NOW - timedelta(hours=1)},
    )
    _, waiting = await stored(world, status="publishing", started_at=NOW)
    await world.repository.update_target(
        world.owner, waiting.id, {TargetStatus.PENDING}, {"next_attempt_at": NOW - timedelta(hours=1)}
    )
    _, unknown = await stored(world, status="failed", started_at=NOW, completed_at=NOW)
    await world.repository.update_target(
        world.owner,
        unknown.id,
        {TargetStatus.PENDING},
        {"status": "unknown", "unknown_since": NOW - timedelta(hours=1), "reconcile_attempts": 1},
    )
    await world.repository.update_target(world.owner, unknown.id, {TargetStatus.UNKNOWN}, {"reconcile_attempts": 1})

    found = await world.repository.stalled_targets(NOW + timedelta(hours=1), 10)

    assert {(item.target_id, item.status) for item in found} >= {
        (silent.id, TargetStatus.UPLOADING),
        (waiting.id, TargetStatus.PENDING),
    }


async def test_reusable_renders_come_from_checkpointed_targets_of_the_same_job_and_aspect(world: World) -> None:
    render = new_id()
    created, target = await stored(world)
    await world.repository.update_target(
        world.owner,
        target.id,
        {TargetStatus.PENDING},
        {"state": {"render": {"renderId": str(render), "aspect": "16:9"}}},
    )
    other_job = new_id()

    assert await world.repository.reusable_renders(world.owner, world.job, "16:9") == [render]
    assert await world.repository.reusable_renders(world.owner, world.job, "9:16") == []
    assert await world.repository.reusable_renders(world.owner, other_job, "16:9") == []
    assert created.job_id == world.job


async def test_publications_page_newest_first_with_status_and_job_filters(
    world: World, rolled_back_session: AsyncSession
) -> None:
    first, _ = await stored(world)
    second, _ = await stored(world, status="cancelled", cancelled_at=NOW)
    third, _ = await stored(world)
    await rolled_back_session.execute(
        text("UPDATE publications SET created_at = :at WHERE id = :id"),
        {"at": NOW - timedelta(hours=2), "id": first.id},
    )
    await rolled_back_session.execute(
        text("UPDATE publications SET created_at = :at WHERE id = :id"),
        {"at": NOW - timedelta(hours=1), "id": second.id},
    )
    await rolled_back_session.execute(
        text("UPDATE publications SET created_at = :at WHERE id = :id"), {"at": NOW, "id": third.id}
    )

    page = await world.repository.page_publications(world.owner, None, 2, status=None, job_id=None)
    rest = await world.repository.page_publications(
        world.owner, Cursor(page[1].created_at, page[1].id), 2, status=None, job_id=None
    )
    cancelled = await world.repository.page_publications(
        world.owner, None, 10, status=PublicationStatus.CANCELLED, job_id=None
    )
    other = await world.repository.page_publications(world.owner, None, 10, status=None, job_id=new_id())

    assert [item.id for item in page] == [third.id, second.id, first.id]
    assert [item.id for item in rest] == [first.id]
    assert [item.id for item in cancelled] == [second.id]
    assert other == []


async def test_targets_can_be_removed_and_a_publication_cascades(
    world: World, rolled_back_session: AsyncSession
) -> None:
    created, target = await stored(world)
    extra = new_target(created.id, (await make_account(world.repository, world.owner, "second")).id)
    await world.repository.add_targets([extra])

    await world.repository.remove_targets(created.id, [target.id])

    remaining = await world.repository.targets_of(world.owner, created.id)
    assert [item.id for item in remaining] == [extra.id]
    await rolled_back_session.execute(text("DELETE FROM publications WHERE id = :id"), {"id": created.id})
    assert await world.repository.targets_for(world.owner, [created.id]) == {created.id: []}
