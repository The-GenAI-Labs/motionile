from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.core.resources import Resources
from motionile.engine.safety import SubjectType
from motionile.modules.audit import AuditContext, record
from motionile.modules.generation import FastCreator, SqlAdmissionRepository, share_service_for
from motionile.modules.moderation.ports import ModerationSettings, NoticeSender, OwnerContact, OwnerRecord
from motionile.modules.moderation.repository import SqlReportRepository
from motionile.modules.moderation.service import ModerationDeps
from motionile.modules.notifications import Notification, TrustTemplateName, enqueue_notification
from motionile.modules.platform import PlatformService
from motionile.modules.safety import SubjectTextScreen
from motionile.modules.users import AccountLimits, UsersService


class PlatformModerationSettings:
    def __init__(self, store: RedisStore) -> None:
        self._store = store

    async def integer(self, session: AsyncSession, key: str) -> int:
        value = await PlatformService(session, self._store).setting_value(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"setting {key} is not an integer")
        return value

    async def boolean(self, session: AsyncSession, key: str) -> bool:
        value = await PlatformService(session, self._store).setting_value(key)
        if not isinstance(value, bool):
            raise TypeError(f"setting {key} is not a boolean")
        return value


class UsersOwnerDirectory:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def owner(self, session: AsyncSession, user_id: UUID) -> OwnerRecord | None:
        user = await UsersService(session).repository.get_any(user_id)
        return OwnerRecord(user.id, user.name, user.status) if user is not None else None

    async def contact(self, session: AsyncSession, user_id: UUID) -> OwnerContact | None:
        contacts = await UsersService(session).primary_verified_contacts(user_id)
        if contacts is None:
            return None
        if contacts.email is not None:
            return OwnerContact(contacts.email, "email")
        if contacts.phone is not None:
            return OwnerContact(contacts.phone, "whatsapp")
        return None

    async def suspend(
        self, session: AsyncSession, user_id: UUID, actor_id: UUID | None, reason: str, context: AuditContext
    ) -> bool:
        service = UsersService(session, self._resources, context)
        return await service.suspend(user_id, actor_user_id=actor_id, reason=reason)


def notice_sender(resources: Resources) -> NoticeSender:
    def send(
        session: AsyncSession, contact: OwnerContact, template: TrustTemplateName, context: dict[str, str]
    ) -> None:
        enqueue_notification(
            resources,
            session,
            Notification(destination=contact.destination, channel=contact.channel, template=template, context=context),
        )

    return send


async def fast_creators(session: AsyncSession, since: datetime, threshold: int, limit: int) -> list[FastCreator]:
    return await SqlAdmissionRepository(session).fast_creators(since, threshold, limit)


def moderation_settings(resources: Resources) -> ModerationSettings:
    return PlatformModerationSettings(resources.redis_store)


def moderation_deps_for(resources: Resources) -> ModerationDeps:
    return ModerationDeps(
        reports=SqlReportRepository,
        shares=share_service_for(resources),
        owners=UsersOwnerDirectory(resources),
        limiter=AccountLimits(resources.redis_store, resources.clock),
        settings=moderation_settings(resources),
        notify=notice_sender(resources),
        audit=record,
        clock=resources.clock,
        screen=SubjectTextScreen(resources, SubjectType.CONTENT_REPORT),
    )
