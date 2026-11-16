from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import FrozenClock
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.modules.credits import CreditsService, GrantCommand, UsageEntry, record_usage
from motionile.modules.generation import SqlAdmissionRepository
from motionile.modules.moderation import ContentReport
from motionile.modules.moderation.repository import Handling, SqlReportRepository
from motionile.modules.notifications.repository import SuppressionRepository
from motionile.modules.retention import DELETE_RULES
from motionile.modules.retention.repository import SqlRetentionRepository
from motionile.modules.support import ContactMessage
from motionile.modules.support.repository import SqlContactRepository
from motionile.modules.users import ConsentOrigin, ConsentVersions, User, UserConsent, UserContact
from motionile.modules.users.consent_repository import ConsentRepository
from motionile.modules.users.consents import ConsentService
from motionile.modules.users.tasks import purge_user

NOW = datetime.now(UTC)
RULES = {rule.name: rule for rule in DELETE_RULES}


async def make_user(session: AsyncSession, email: str, *, status: str = "active") -> UUID:
    user_id = new_id()
    session.add(
        User(
            id=user_id,
            name="Trust",
            status=status,
            deleted_at=NOW - timedelta(days=31) if status == "deleted" else None,
        )
    )
    await session.flush()
    session.add(UserContact(id=new_id(), user_id=user_id, kind="email", value=email, is_primary=True, verified_at=NOW))
    await session.flush()
    return user_id


async def test_a_repeated_bounce_upserts_and_a_complaint_is_never_downgraded(rolled_back_session: AsyncSession) -> None:
    store = SuppressionRepository(rolled_back_session)

    created = await store.upsert("Gone@Example.com", "complaint", source_event="m-1", details={"a": 1})
    repeated = await store.upsert("gone@example.com", "bounce", source_event="m-2", details={})

    assert created is True
    assert repeated is False
    row = await store.find("GONE@example.com")
    assert row is not None
    assert (row.reason, row.source_event) == ("complaint", "m-2")
    assert await store.suppressed(["gone@EXAMPLE.com", "other@example.com"]) == frozenset({"gone@example.com"})
    assert await store.forget(["GONE@example.com"]) == 1


async def test_velocity_reports_are_found_handled_once_and_forget_reporters(rolled_back_session: AsyncSession) -> None:
    owner = await make_user(rolled_back_session, f"owner-{new_id()}@example.com")
    store = SqlReportRepository(rolled_back_session)

    report = await store.insert_velocity_report(owner, "40 videos in an hour")

    assert await store.recent_velocity_report(owner, NOW - timedelta(days=1))
    handling = Handling("dismissed", None, None, NOW, "Batch import by a teacher")
    assert await store.handle(report.id, handling)
    assert not await store.handle(report.id, handling)
    page = await store.page("dismissed", "job_velocity", None, 10)
    assert [row.id for row in page] == [report.id]


async def test_a_system_report_with_a_reporter_is_refused_by_the_database(rolled_back_session: AsyncSession) -> None:
    owner = await make_user(rolled_back_session, f"owner-{new_id()}@example.com")
    rolled_back_session.add(
        ContentReport(
            id=new_id(),
            subject_type="account",
            subject_user_id=owner,
            reporter_id=owner,
            source="system",
            reason="job_velocity",
        )
    )

    with pytest.raises(DBAPIError):
        async with rolled_back_session.begin_nested():
            await rolled_back_session.flush()


async def test_contact_messages_are_marked_once_and_purged_with_their_sender(rolled_back_session: AsyncSession) -> None:
    sender = await make_user(rolled_back_session, f"sender-{new_id()}@example.com")
    store = SqlContactRepository(rolled_back_session)
    row = await store.insert(
        user_id=sender, name="A", email="a@example.com", subject="S", body="B", ip="203.0.113.1", user_agent=None
    )

    assert await store.mark(row.id, "handled", None, NOW)
    assert not await store.mark(row.id, "spam", None, NOW)
    assert await store.delete_for_user(sender) == 1


async def test_consents_are_append_only_and_purged_only_for_a_user_past_the_purge_window(
    rolled_back_session: AsyncSession,
) -> None:
    user = await make_user(rolled_back_session, f"consent-{new_id()}@example.com")
    repository = ConsentRepository(rolled_back_session)

    async def versions() -> ConsentVersions:
        return ConsentVersions("2026-11-04", "2026-11-04")

    service = ConsentService(repository, versions, FrozenClock(NOW))
    await service.record(user, await versions(), "registration", ConsentOrigin("203.0.113.1", "Firefox"))

    assert await repository.latest_versions(user) == {"terms": "2026-11-04", "privacy": "2026-11-04"}
    assert not await service.required(user)
    with pytest.raises(DBAPIError):
        async with rolled_back_session.begin_nested():
            await rolled_back_session.execute(
                update(UserConsent).where(UserConsent.user_id == user).values(version="x")
            )
    assert await repository.purge(user) == 0
    await rolled_back_session.execute(
        update(User).where(User.id == user).values(status="deleted", deleted_at=NOW - timedelta(days=31))
    )
    assert await repository.purge(user) == 2


async def test_retention_deletes_only_rows_past_their_window(rolled_back_session: AsyncSession) -> None:
    store = SqlContactRepository(rolled_back_session)
    old = await store.insert(
        user_id=None, name="Old", email="o@example.com", subject="S", body="B", ip=None, user_agent=None
    )
    recent = await store.insert(
        user_id=None, name="New", email="n@example.com", subject="S", body="B", ip=None, user_agent=None
    )
    await rolled_back_session.execute(
        update(ContactMessage).where(ContactMessage.id == old.id).values(created_at=NOW - timedelta(days=731))
    )

    removed = await SqlRetentionRepository(rolled_back_session).delete_batch(RULES["contact_messages"], NOW)

    remaining = set(await rolled_back_session.scalars(select(ContactMessage.id)))
    assert removed >= 1
    assert old.id not in remaining
    assert recent.id in remaining


async def test_the_spend_total_counts_today_only(rolled_back_session: AsyncSession) -> None:
    user = await make_user(rolled_back_session, f"spend-{new_id()}@example.com")
    start = NOW.replace(hour=0, minute=0, second=0, microsecond=0)
    before = await SqlAdmissionRepository(rolled_back_session).spend_since(start)
    await record_usage(
        rolled_back_session,
        UsageEntry(user_id=user, stage="plan", provider="fake", key=f"k-{new_id()}", cost_micros_usd=700),
    )

    assert await SqlAdmissionRepository(rolled_back_session).spend_since(start) == before + 700


async def test_a_purged_user_with_credits_is_anonymized_and_one_without_is_deleted(
    resources: Resources, rolled_back_session: AsyncSession
) -> None:
    funded = await make_user(rolled_back_session, f"funded-{new_id()}@example.com", status="deleted")
    plain = await make_user(rolled_back_session, f"plain-{new_id()}@example.com", status="deleted")
    await CreditsService(resources.clock, resources.settings.billing).grant(
        rolled_back_session, GrantCommand(funded, 10, "promo", f"welcome:{funded}")
    )
    for user_id in (funded, plain):
        row = await rolled_back_session.get(User, user_id)
        assert row is not None
        await purge_user(resources, rolled_back_session, row)

    kept = await rolled_back_session.get(User, funded)
    assert kept is not None
    assert (kept.name, kept.status) == (None, "deleted")
    contacts = await rolled_back_session.scalars(select(UserContact).where(UserContact.user_id == funded))
    assert list(contacts) == []
    assert await rolled_back_session.get(User, plain) is None
