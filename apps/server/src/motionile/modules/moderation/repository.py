from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor, keyset_page
from motionile.modules.moderation.domain import SYSTEM_SOURCE, USER_SOURCE, VELOCITY_REASON
from motionile.modules.moderation.models import ContentReport


@dataclass(frozen=True, slots=True)
class NewShareReport:
    share_link_id: UUID
    job_id: UUID
    subject_user_id: UUID
    reason: str
    details: str | None
    reporter_id: UUID | None
    reporter_email: str | None
    reporter_ip: str | None


@dataclass(frozen=True, slots=True)
class Handling:
    status: str
    action: str | None
    handled_by: UUID | None
    handled_at: datetime
    resolution: str | None


class SqlReportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def has_open_duplicate(
        self, share_link_id: UUID, reporter_id: UUID | None, reporter_ip: str | None, since: datetime
    ) -> bool:
        reporter = ContentReport.reporter_id == reporter_id if reporter_id is not None else None
        address = ContentReport.reporter_ip == reporter_ip if reporter_ip is not None else None
        matches = [condition for condition in (reporter, address) if condition is not None]
        if not matches:
            return False
        statement = select(
            exists().where(
                ContentReport.share_link_id == share_link_id,
                ContentReport.status == "open",
                ContentReport.created_at >= since,
                or_(*matches),
            )
        )
        return bool(await self.session.scalar(statement))

    async def insert_share_report(self, report: NewShareReport) -> ContentReport:
        row = ContentReport(
            id=new_id(),
            subject_type="share_link",
            share_link_id=report.share_link_id,
            job_id=report.job_id,
            subject_user_id=report.subject_user_id,
            reporter_id=report.reporter_id,
            source=USER_SOURCE,
            reason=report.reason,
            details=report.details,
            reporter_email=report.reporter_email,
            reporter_ip=report.reporter_ip,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def insert_velocity_report(self, user_id: UUID, details: str) -> ContentReport:
        row = ContentReport(
            id=new_id(),
            subject_type="account",
            subject_user_id=user_id,
            source=SYSTEM_SOURCE,
            reason=VELOCITY_REASON,
            details=details,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def recent_velocity_report(self, user_id: UUID, since: datetime) -> bool:
        statement = select(
            exists().where(
                ContentReport.subject_user_id == user_id,
                ContentReport.reason == VELOCITY_REASON,
                ContentReport.created_at >= since,
            )
        )
        return bool(await self.session.scalar(statement))

    async def get(self, report_id: UUID, *, lock: bool = False) -> ContentReport | None:
        statement = select(ContentReport).where(ContentReport.id == report_id)
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def page(
        self, status: str | None, reason: str | None, cursor: Cursor | None, limit: int
    ) -> list[ContentReport]:
        statement = select(ContentReport)
        if status is not None:
            statement = statement.where(ContentReport.status == status)
        if reason is not None:
            statement = statement.where(ContentReport.reason == reason)
        statement = keyset_page(
            statement, created_at=ContentReport.created_at, id_=ContentReport.id, cursor=cursor, limit=limit
        )
        return list(await self.session.scalars(statement))

    async def prior_reports(self, subject_user_id: UUID, exclude_id: UUID) -> int:
        statement = select(func.count()).where(
            ContentReport.subject_user_id == subject_user_id, ContentReport.id != exclude_id
        )
        return int(await self.session.scalar(statement) or 0)

    async def handle(self, report_id: UUID, handling: Handling) -> bool:
        statement = (
            update(ContentReport)
            .where(ContentReport.id == report_id, ContentReport.status == "open")
            .values(
                status=handling.status,
                action=handling.action,
                handled_by=handling.handled_by,
                handled_at=handling.handled_at,
                resolution=handling.resolution,
                updated_at=func.now(),
            )
            .returning(ContentReport.id)
        )
        return (await self.session.scalar(statement)) is not None

    async def forget_reporter(self, reporter_id: UUID) -> int:
        statement = (
            update(ContentReport)
            .where(ContentReport.reporter_id == reporter_id)
            .values(reporter_id=None, reporter_email=None, reporter_ip=None, updated_at=func.now())
            .returning(ContentReport.id)
        )
        return len(list(await self.session.scalars(statement)))
