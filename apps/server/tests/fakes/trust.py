from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.modules.audit import AuditContext, AuditEvent
from motionile.modules.generation import FastCreator, ShareSubject, ShareTarget
from motionile.modules.moderation import ContentReport
from motionile.modules.moderation.ports import OwnerContact, OwnerRecord
from motionile.modules.moderation.repository import Handling, NewShareReport
from motionile.modules.notifications import TrustTemplateName
from motionile.modules.support import ContactMessage
from motionile.modules.users import AccountLimit, UserConsent


@asynccontextmanager
async def fake_transaction() -> AsyncGenerator[AsyncSession]:
    async with AsyncSession() as session:
        yield session


@dataclass
class AuditTrail:
    events: list[AuditEvent] = field(default_factory=list[AuditEvent])

    async def record(self, session: AsyncSession, event: AuditEvent, context: AuditContext | None = None) -> UUID:
        del session, context
        self.events.append(event)
        return new_id()

    def actions(self) -> list[str]:
        return [event.action for event in self.events]


@dataclass
class ReportWorld:
    clock: Clock
    reports: dict[UUID, ContentReport] = field(default_factory=dict[UUID, ContentReport])

    def store(self, session: AsyncSession) -> "FakeReportStore":
        del session
        return FakeReportStore(self)


class FakeReportStore:
    def __init__(self, world: ReportWorld) -> None:
        self.world = world

    async def has_open_duplicate(
        self, share_link_id: UUID, reporter_id: UUID | None, reporter_ip: str | None, since: datetime
    ) -> bool:
        return any(
            report.share_link_id == share_link_id
            and report.status == "open"
            and report.created_at >= since
            and (
                (reporter_id is not None and report.reporter_id == reporter_id)
                or (reporter_ip is not None and report.reporter_ip == reporter_ip)
            )
            for report in self.world.reports.values()
        )

    async def insert_share_report(self, report: NewShareReport) -> ContentReport:
        return self._row(
            subject_type="share_link",
            share_link_id=report.share_link_id,
            job_id=report.job_id,
            subject_user_id=report.subject_user_id,
            reporter_id=report.reporter_id,
            source="user",
            reason=report.reason,
            details=report.details,
            reporter_email=report.reporter_email,
            reporter_ip=report.reporter_ip,
        )

    async def insert_velocity_report(self, user_id: UUID, details: str) -> ContentReport:
        return self._row(
            subject_type="account",
            share_link_id=None,
            job_id=None,
            subject_user_id=user_id,
            reporter_id=None,
            source="system",
            reason="job_velocity",
            details=details,
            reporter_email=None,
            reporter_ip=None,
        )

    def _row(self, **values: Any) -> ContentReport:
        now = self.world.clock.now()
        row = ContentReport(
            id=new_id(),
            voice_id=None,
            status="open",
            action=None,
            handled_by=None,
            handled_at=None,
            resolution=None,
            created_at=now,
            updated_at=now,
            **values,
        )
        self.world.reports[row.id] = row
        return row

    async def recent_velocity_report(self, user_id: UUID, since: datetime) -> bool:
        return any(
            report.subject_user_id == user_id and report.reason == "job_velocity" and report.created_at >= since
            for report in self.world.reports.values()
        )

    async def get(self, report_id: UUID, *, lock: bool = False) -> ContentReport | None:
        del lock
        return self.world.reports.get(report_id)

    async def page(
        self, status: str | None, reason: str | None, cursor: Cursor | None, limit: int
    ) -> list[ContentReport]:
        rows = [
            report
            for report in self.world.reports.values()
            if (status is None or report.status == status) and (reason is None or report.reason == reason)
        ]
        rows.sort(key=lambda row: (row.created_at, row.id), reverse=True)
        if cursor is not None:
            rows = [row for row in rows if (row.created_at, row.id) < (cursor.created_at, cursor.id)]
        return rows[: limit + 1]

    async def prior_reports(self, subject_user_id: UUID, exclude_id: UUID) -> int:
        return sum(
            1
            for report in self.world.reports.values()
            if report.subject_user_id == subject_user_id and report.id != exclude_id
        )

    async def handle(self, report_id: UUID, handling: Handling) -> bool:
        del handling
        report = self.world.reports.get(report_id)
        return report is not None and report.status == "open"


@dataclass
class FakeShares:
    targets: dict[str, ShareTarget] = field(default_factory=dict[str, ShareTarget])
    subjects: dict[UUID, ShareSubject] = field(default_factory=dict[UUID, ShareSubject])
    blocked: dict[UUID, str] = field(default_factory=dict[UUID, str])

    def publish(self, slug: str, owner_id: UUID, title: str = "Redis caching") -> ShareTarget:
        target = ShareTarget(link_id=new_id(), job_id=new_id(), owner_id=owner_id)
        self.targets[slug] = target
        self.subjects[target.link_id] = ShareSubject(
            link_id=target.link_id,
            slug=slug,
            url=f"https://motionile.test/v/{slug}",
            job_id=target.job_id,
            owner_id=owner_id,
            title=title,
            voice_id=None,
            voice_is_cloned=False,
            revoked_at=None,
            blocked_at=None,
            block_reason=None,
        )
        return target

    async def report_target(self, session: AsyncSession, slug: str) -> ShareTarget | None:
        del session
        target = self.targets.get(slug)
        return target if target is not None and target.link_id not in self.blocked else None

    async def subject(self, session: AsyncSession, link_id: UUID) -> ShareSubject | None:
        del session
        return self.subjects.get(link_id)

    async def block(self, session: AsyncSession, link_id: UUID, moderator_id: UUID | None, reason: str) -> bool:
        del session, moderator_id
        if link_id in self.blocked:
            return False
        self.blocked[link_id] = reason
        return True

    async def unblock(self, session: AsyncSession, link_id: UUID) -> bool:
        del session
        return self.blocked.pop(link_id, None) is not None


@dataclass
class FakeOwners:
    owners: dict[UUID, OwnerRecord] = field(default_factory=dict[UUID, OwnerRecord])
    contacts: dict[UUID, OwnerContact] = field(default_factory=dict[UUID, OwnerContact])
    suspended: list[tuple[UUID, str]] = field(default_factory=list[tuple[UUID, str]])

    def add(self, user_id: UUID, email: str | None = "owner@example.com") -> None:
        self.owners[user_id] = OwnerRecord(user_id, "Owner", "active")
        if email is not None:
            self.contacts[user_id] = OwnerContact(email, "email")

    async def owner(self, session: AsyncSession, user_id: UUID) -> OwnerRecord | None:
        del session
        return self.owners.get(user_id)

    async def contact(self, session: AsyncSession, user_id: UUID) -> OwnerContact | None:
        del session
        return self.contacts.get(user_id)

    async def suspend(
        self, session: AsyncSession, user_id: UUID, actor_id: UUID | None, reason: str, context: AuditContext
    ) -> bool:
        del session, actor_id, context
        current = self.owners[user_id]
        if current.status == "suspended":
            return False
        self.owners[user_id] = OwnerRecord(user_id, current.name, "suspended")
        self.suspended.append((user_id, reason))
        return True


@dataclass
class FakeLimiter:
    clock: Clock
    limits: dict[UUID, AccountLimit] = field(default_factory=dict[UUID, AccountLimit])

    async def apply(self, user_id: UUID, duration: timedelta, *, source: str) -> AccountLimit:
        limit = AccountLimit(self.clock.now() + duration, source)
        self.limits[user_id] = limit
        return limit

    async def lift(self, user_id: UUID) -> bool:
        return self.limits.pop(user_id, None) is not None

    async def active(self, user_id: UUID) -> AccountLimit | None:
        limit = self.limits.get(user_id)
        return limit if limit is not None and limit.until > self.clock.now() else None


@dataclass
class FakeSettings:
    integers: dict[str, int] = field(
        default_factory=lambda: {"abuse.auto_limit_hours": 24, "abuse.velocity_jobs_per_hour": 30}
    )
    booleans: dict[str, bool] = field(default_factory=lambda: {"abuse.auto_limit_enabled": True})

    async def integer(self, session: AsyncSession, key: str) -> int:
        del session
        return self.integers[key]

    async def boolean(self, session: AsyncSession, key: str) -> bool:
        del session
        return self.booleans[key]


@dataclass
class SentNotices:
    notices: list[tuple[OwnerContact, TrustTemplateName, dict[str, str]]] = field(
        default_factory=list[tuple[OwnerContact, TrustTemplateName, dict[str, str]]]
    )

    def send(
        self, session: AsyncSession, contact: OwnerContact, template: TrustTemplateName, context: dict[str, str]
    ) -> None:
        del session
        self.notices.append((contact, template, context))

    def templates(self) -> list[str]:
        return [template for _, template, _ in self.notices]


@dataclass
class FakeCreators:
    creators: list[FastCreator] = field(default_factory=list[FastCreator])

    async def __call__(self, session: AsyncSession, since: datetime, threshold: int, limit: int) -> list[FastCreator]:
        del session, since
        return [creator for creator in self.creators if creator.jobs > threshold][:limit]


@dataclass
class ContactWorld:
    clock: Clock
    messages: dict[UUID, ContactMessage] = field(default_factory=dict[UUID, ContactMessage])

    def store(self, session: AsyncSession) -> "FakeContactStore":
        del session
        return FakeContactStore(self)


class FakeContactStore:
    def __init__(self, world: ContactWorld) -> None:
        self.world = world

    async def insert(  # noqa: PLR0913
        self,
        *,
        user_id: UUID | None,
        name: str,
        email: str,
        subject: str,
        body: str,
        ip: str | None,
        user_agent: str | None,
    ) -> ContactMessage:
        now = self.world.clock.now()
        row = ContactMessage(
            id=new_id(),
            user_id=user_id,
            name=name,
            email=email,
            subject=subject,
            body=body,
            status="new",
            handled_by=None,
            handled_at=None,
            ip=ip,
            user_agent=user_agent,
            created_at=now,
            updated_at=now,
        )
        self.world.messages[row.id] = row
        return row

    async def get(self, message_id: UUID, *, lock: bool = False) -> ContactMessage | None:
        del lock
        return self.world.messages.get(message_id)

    async def page(self, status: str | None, cursor: Cursor | None, limit: int) -> list[ContactMessage]:
        del cursor
        rows = [row for row in self.world.messages.values() if status is None or row.status == status]
        rows.sort(key=lambda row: (row.created_at, row.id), reverse=True)
        return rows[: limit + 1]

    async def mark(self, message_id: UUID, status: str, handled_by: UUID | None, at: datetime) -> bool:
        del status, handled_by, at
        row = self.world.messages.get(message_id)
        return row is not None and row.status == "new"


@dataclass
class ConsentWorld:
    rows: list[UserConsent] = field(default_factory=list[UserConsent])

    async def latest_versions(self, user_id: UUID) -> dict[str, str]:
        latest: dict[str, str] = {}
        for row in sorted(self.rows, key=lambda item: item.accepted_at):
            if row.user_id == user_id:
                latest[row.document] = row.version
        return latest

    async def history(self, user_id: UUID) -> list[UserConsent]:
        return sorted(
            (row for row in self.rows if row.user_id == user_id), key=lambda item: item.accepted_at, reverse=True
        )

    async def add(self, consents: Sequence[UserConsent]) -> None:
        self.rows.extend(consents)
