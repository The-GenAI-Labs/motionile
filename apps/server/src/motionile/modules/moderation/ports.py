from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.pagination import Cursor
from motionile.modules.audit import AuditContext, AuditEvent
from motionile.modules.generation import FastCreator, ShareSubject, ShareTarget
from motionile.modules.moderation.models import ContentReport
from motionile.modules.moderation.repository import Handling, NewShareReport
from motionile.modules.notifications import TrustTemplateName
from motionile.modules.users import AccountLimit


@dataclass(frozen=True, slots=True)
class OwnerRecord:
    id: UUID
    name: str | None
    status: str


@dataclass(frozen=True, slots=True)
class OwnerContact:
    destination: str
    channel: Literal["email", "whatsapp"]


class ReportStore(Protocol):
    async def has_open_duplicate(
        self, share_link_id: UUID, reporter_id: UUID | None, reporter_ip: str | None, since: datetime
    ) -> bool: ...

    async def insert_share_report(self, report: NewShareReport) -> ContentReport: ...

    async def insert_velocity_report(self, user_id: UUID, details: str) -> ContentReport: ...

    async def recent_velocity_report(self, user_id: UUID, since: datetime) -> bool: ...

    async def get(self, report_id: UUID, *, lock: bool = False) -> ContentReport | None: ...

    async def page(
        self, status: str | None, reason: str | None, cursor: Cursor | None, limit: int
    ) -> list[ContentReport]: ...

    async def prior_reports(self, subject_user_id: UUID, exclude_id: UUID) -> int: ...

    async def handle(self, report_id: UUID, handling: Handling) -> bool: ...


class ShareModeration(Protocol):
    async def report_target(self, session: AsyncSession, slug: str) -> ShareTarget | None: ...

    async def subject(self, session: AsyncSession, link_id: UUID) -> ShareSubject | None: ...

    async def block(self, session: AsyncSession, link_id: UUID, moderator_id: UUID | None, reason: str) -> bool: ...

    async def unblock(self, session: AsyncSession, link_id: UUID) -> bool: ...


class OwnerDirectory(Protocol):
    async def owner(self, session: AsyncSession, user_id: UUID) -> OwnerRecord | None: ...

    async def contact(self, session: AsyncSession, user_id: UUID) -> OwnerContact | None: ...

    async def suspend(
        self, session: AsyncSession, user_id: UUID, actor_id: UUID | None, reason: str, context: AuditContext
    ) -> bool: ...


class AccountLimiter(Protocol):
    async def apply(self, user_id: UUID, duration: timedelta, *, source: str) -> AccountLimit: ...

    async def lift(self, user_id: UUID) -> bool: ...

    async def active(self, user_id: UUID) -> AccountLimit | None: ...


class ModerationSettings(Protocol):
    async def integer(self, session: AsyncSession, key: str) -> int: ...

    async def boolean(self, session: AsyncSession, key: str) -> bool: ...


type ReportStoreFactory = Callable[[AsyncSession], ReportStore]
type NoticeSender = Callable[[AsyncSession, OwnerContact, TrustTemplateName, dict[str, str]], None]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[object]]
type FastCreatorQuery = Callable[[AsyncSession, datetime, int, int], Awaitable[list[FastCreator]]]
