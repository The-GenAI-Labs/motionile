from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.engine.safety import SubjectType
from motionile.modules.audit import record
from motionile.modules.notifications import Notification, enqueue_notification
from motionile.modules.platform import PlatformService
from motionile.modules.safety import SubjectTextScreen
from motionile.modules.support.repository import SqlContactRepository
from motionile.modules.support.service import SUPPORT_SETTING, MessageSender, SupportAddress, SupportDeps


def platform_support_address(resources: Resources) -> SupportAddress:
    async def read(session: AsyncSession) -> str:
        value = await PlatformService(session, resources.redis_store).setting_value(SUPPORT_SETTING)
        return value if isinstance(value, str) else ""

    return read


def queued_sender(resources: Resources) -> MessageSender:
    def send(session: AsyncSession, message: Notification) -> None:
        enqueue_notification(resources, session, message)

    return send


def support_deps_for(resources: Resources) -> SupportDeps:
    return SupportDeps(
        contacts=SqlContactRepository,
        support_address=platform_support_address(resources),
        send=queued_sender(resources),
        audit=record,
        clock=resources.clock,
        screen=SubjectTextScreen(resources, SubjectType.CONTACT_MESSAGE),
    )
