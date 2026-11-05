import json
from datetime import timedelta
from typing import Any, cast
from uuid import UUID

import pytest
from tests.fakes.platforms import articles, linkedin
from tests.fakes.platforms.wire import timing_out
from tests.integration.publishing.scenarios import fake_of, rejected
from tests.integration.publishing.support import FUNDS, PLATFORM_PRICE, PublishingRig, create_owner_with_job

from motionile.core.ids import new_id
from motionile.core.storage.s3 import S3Storage
from motionile.modules.credits import CreditsService
from motionile.modules.publishing import Publication, PublicationTarget
from motionile.modules.publishing.domain import Platform, PublicationStatus, TargetStatus
from motionile.modules.users import export_registry, purge_registry
from motionile.modules.users.tasks import PURGE_RETENTION, purge_expired_users

PUBLISHING_ROWS = {
    "publications": "SELECT count(*) FROM publications WHERE user_id = :u",
    "targets": (
        "SELECT count(*) FROM publication_targets t JOIN publications p ON p.id = t.publication_id WHERE p.user_id = :u"
    ),
    "accounts": "SELECT count(*) FROM connected_accounts WHERE user_id = :u",
    "credentials": (
        "SELECT count(*) FROM account_credentials c JOIN connected_accounts a ON a.id = c.connected_account_id "
        "WHERE a.user_id = :u"
    ),
}


@pytest.fixture
async def purge_rig(rig: PublishingRig) -> PublishingRig:
    storage = rig.resources.storage
    assert isinstance(storage, S3Storage)
    await storage.ensure_bucket()
    return rig


async def row_counts(rig: PublishingRig, user_id: UUID) -> dict[str, int]:
    return {name: int(await rig.scalar(statement, u=user_id)) for name, statement in PUBLISHING_ROWS.items()}


async def settled_history(rig: PublishingRig) -> tuple[UUID, list[UUID]]:
    youtube = await rig.connect(Platform.YOUTUBE)
    devto = await rig.connect(Platform.DEVTO)
    hashnode = await rig.connect(Platform.HASHNODE)
    linkedin_account = await rig.connect(Platform.LINKEDIN)
    fake_of(rig.world, Platform.DEVTO).faults.inject(articles.OP_DEVTO_CREATE, rejected(Platform.DEVTO))
    rig.world.linkedin.faults.inject(linkedin.OP_POST, timing_out(), after_effect=True)
    mixed = await rig.publish(
        [
            rig.target(Platform.YOUTUBE, youtube),
            rig.target(Platform.DEVTO, devto),
            rig.target(Platform.HASHNODE, hashnode),
            rig.target(Platform.LINKEDIN, linkedin_account),
        ]
    )
    await rig.pump(advance=True)
    return mixed, [youtube.id, devto.id, hashnode.id, linkedin_account.id]


async def test_the_user_purge_removes_the_publishing_history_and_returns_every_reservation(
    purge_rig: PublishingRig,
) -> None:
    rig = purge_rig
    mixed, account_ids = await settled_history(rig)
    scheduled = await rig.publish(
        [rig.target(Platform.DEVTO, await rig.connect(Platform.DEVTO))],
        scheduled_at=rig.clock.now() + timedelta(hours=6),
    )
    draft = await rig.create([rig.target(Platform.HASHNODE, await rig.connect(Platform.HASHNODE))])
    other_owner, _ = await create_owner_with_job(rig.database)
    await rig.connect(Platform.DEVTO, user_id=other_owner)
    view = await rig.view(mixed)
    assert {target.status for target in view.targets} == {
        TargetStatus.PUBLISHED,
        TargetStatus.FAILED,
        TargetStatus.UNKNOWN,
    }
    assert (await rig.view(scheduled)).status is PublicationStatus.SCHEDULED
    assert (await rig.view(draft)).status is PublicationStatus.DRAFT
    assert await rig.wallet() == (FUNDS - 2 * PLATFORM_PRICE, PLATFORM_PRICE)
    ledger_rows = await rig.scalar("SELECT count(*) FROM credit_ledger WHERE user_id = :u", u=rig.owner)

    async with rig.database.transaction() as session:
        exported = cast("dict[str, Any]", (await export_registry.export(session, rig.owner))["publishing"])
    dumped = json.dumps(exported)
    tokens = [(await rig.stored_tokens(account_id)).access_token.get_secret_value() for account_id in account_ids]
    assert len(exported["publications"]) == 3
    assert all(token not in dumped for token in tokens)
    assert '"state"' not in dumped

    async with rig.database.transaction() as session:
        await purge_registry.run(rig.resources, session, rig.owner)

    assert await row_counts(rig, rig.owner) == dict.fromkeys(PUBLISHING_ROWS, 0)
    assert await rig.wallet() == (FUNDS - 2 * PLATFORM_PRICE, 0)
    assert (
        await rig.scalar(
            "SELECT count(*) FROM credit_reservations WHERE user_id = :u AND status = 'active'", u=rig.owner
        )
        == 0
    )
    assert await rig.scalar("SELECT count(*) FROM credit_ledger WHERE user_id = :u", u=rig.owner) > ledger_rows
    async with rig.database.transaction() as session:
        violations = await CreditsService(rig.clock, rig.resources.settings.billing).check_integrity(session)
    assert violations == []
    assert await row_counts(rig, other_owner) == {"publications": 0, "targets": 0, "accounts": 1, "credentials": 1}


async def test_the_user_purge_hard_deletes_a_user_with_publication_history_on_real_postgres(
    purge_rig: PublishingRig,
) -> None:
    rig = purge_rig
    leaver, job_id = await create_owner_with_job(rig.database)
    devto = await rig.connect(Platform.DEVTO, user_id=leaver)
    hashnode = await rig.connect(Platform.HASHNODE, user_id=leaver)
    async with rig.database.transaction() as session:
        for status, account_id, platform in (
            ("published", devto.id, "devto"),
            ("failed", hashnode.id, "hashnode"),
        ):
            publication = Publication(id=new_id(), user_id=leaver, job_id=job_id, master_caption="Gone soon")
            session.add(publication)
            await session.flush()
            session.add(
                PublicationTarget(
                    id=new_id(),
                    publication_id=publication.id,
                    connected_account_id=account_id,
                    platform=platform,
                    aspect="16:9",
                    status=status,
                    published_at=rig.clock.now() if status == "published" else None,
                    external_url="https://dev.to/leaver/post" if status == "published" else None,
                )
            )
    assert await row_counts(rig, leaver) == {"publications": 2, "targets": 2, "accounts": 2, "credentials": 2}
    deleted_at = rig.clock.now() - PURGE_RETENTION - timedelta(days=1)
    await rig.scalar(
        "UPDATE users SET status = 'deleted', deleted_at = :at, name = 'Leaver' WHERE id = :u RETURNING 1",
        at=deleted_at,
        u=leaver,
    )

    purged = await purge_expired_users(rig.resources)

    assert purged == 1
    assert await rig.scalar("SELECT count(*) FROM users WHERE id = :u", u=leaver) == 0
    assert await row_counts(rig, leaver) == dict.fromkeys(PUBLISHING_ROWS, 0)
    assert await rig.scalar("SELECT count(*) FROM users WHERE id = :u", u=rig.owner) == 1
