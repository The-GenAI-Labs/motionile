from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.pagination import Cursor, CursorCodec, build_page
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.notifications import Notification
from motionile.modules.support.exceptions import ContactMessageHandledError, ContactMessageNotFoundError
from motionile.modules.support.models import ContactMessage
from motionile.modules.support.schemas import (
    ContactCreateRequest,
    ContactMessageDetail,
    ContactMessagePage,
    ContactMessageQuery,
    ContactMessageSummary,
    ContactReceipt,
    ContactStatusRequest,
)

SUPPORT_SETTING: Final = "support.email"
CONTEXT_VALUE_LIMIT: Final = 200
USER_AGENT_LIMIT: Final = 512
AUDIT_TARGET: Final = "contact_message"

logger = structlog.get_logger(__name__)


class ContactStore(Protocol):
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
    ) -> ContactMessage: ...

    async def get(self, message_id: UUID, *, lock: bool = False) -> ContactMessage | None: ...

    async def page(self, status: str | None, cursor: Cursor | None, limit: int) -> list[ContactMessage]: ...

    async def mark(self, message_id: UUID, status: str, handled_by: UUID | None, at: datetime) -> bool: ...


type ContactStoreFactory = Callable[[AsyncSession], ContactStore]
type SupportAddress = Callable[[AsyncSession], Awaitable[str]]
type MessageSender = Callable[[AsyncSession, Notification], None]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[object]]


class TextScreen(Protocol):
    async def screen(self, user_id: UUID | None, text: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class ContactOrigin:
    user_id: UUID | None
    ip: str | None
    user_agent: str | None


@dataclass(frozen=True, slots=True)
class SupportAgent:
    user_id: UUID | None
    context: AuditContext


@dataclass(frozen=True, slots=True)
class SupportDeps:
    contacts: ContactStoreFactory
    support_address: SupportAddress
    send: MessageSender
    audit: AuditRecorder
    clock: Clock
    screen: TextScreen


def summary_of(row: ContactMessage) -> ContactMessageSummary:
    return ContactMessageSummary.model_validate(row)


def detail_of(row: ContactMessage) -> ContactMessageDetail:
    return ContactMessageDetail(
        **summary_of(row).model_dump(),
        body=row.body,
        handled_by=row.handled_by,
        ip=str(row.ip) if row.ip is not None else None,
        user_agent=row.user_agent,
    )


def notification_for(row: ContactMessage, destination: str) -> Notification:
    context = {"From": row.name, "Subject": row.subject, "Message": str(row.id)}
    email = str(row.email)
    if len(email) <= CONTEXT_VALUE_LIMIT:
        context["Email"] = email
    return Notification(
        destination=destination,
        channel="email",
        template="support_message",
        context=context,
        body=row.body,
        reply_to=email,
    )


class ContactService:
    def __init__(self, deps: SupportDeps) -> None:
        self._deps = deps

    async def submit(
        self, session: AsyncSession, request: ContactCreateRequest, origin: ContactOrigin
    ) -> ContactReceipt:
        held = await self._deps.screen.screen(origin.user_id, f"{request.subject}\n\n{request.body}")
        row = await self._deps.contacts(session).insert(
            user_id=origin.user_id,
            name=request.name,
            email=str(request.email),
            subject=request.subject,
            body=request.body,
            ip=origin.ip,
            user_agent=origin.user_agent[:USER_AGENT_LIMIT] if origin.user_agent else None,
        )
        if held:
            logger.info("support.message_held", message_id=str(row.id))
            return ContactReceipt()
        destination = await self._deps.support_address(session)
        if destination:
            self._deps.send(session, notification_for(row, destination))
        else:
            logger.warning("support.address_missing", message_id=str(row.id))
        logger.info("support.message_received", message_id=str(row.id))
        return ContactReceipt()


class SupportInbox:
    def __init__(self, deps: SupportDeps) -> None:
        self._deps = deps

    async def page(
        self, session: AsyncSession, agent: SupportAgent, query: ContactMessageQuery, codec: CursorCodec
    ) -> ContactMessagePage:
        cursor = codec.decode(query.cursor) if query.cursor else None
        rows = await self._deps.contacts(session).page(query.status, cursor, query.limit)
        items, next_cursor = build_page(
            rows, limit=query.limit, codec=codec, key=lambda row: Cursor(row.created_at, row.id)
        )
        await self._audit(session, agent, "support.messages.listed", None, {"count": len(items)})
        return ContactMessagePage(items=[summary_of(row) for row in items], next_cursor=next_cursor)

    async def detail(self, session: AsyncSession, agent: SupportAgent, message_id: UUID) -> ContactMessageDetail:
        row = await self._deps.contacts(session).get(message_id)
        if row is None:
            raise ContactMessageNotFoundError
        await self._audit(session, agent, "support.message.read", message_id, {})
        return detail_of(row)

    async def mark(
        self, session: AsyncSession, agent: SupportAgent, message_id: UUID, request: ContactStatusRequest
    ) -> ContactMessageDetail:
        store = self._deps.contacts(session)
        row = await store.get(message_id, lock=True)
        if row is None:
            raise ContactMessageNotFoundError
        if row.status == request.status:
            return detail_of(row)
        if row.status != "new":
            raise ContactMessageHandledError
        now = self._deps.clock.now()
        if not await store.mark(message_id, request.status, agent.user_id, now):
            raise ContactMessageHandledError
        row.status = request.status
        row.handled_by = agent.user_id
        row.handled_at = now
        await self._audit(session, agent, "support.message.marked", message_id, {"status": request.status})
        return detail_of(row)

    async def _audit(
        self,
        session: AsyncSession,
        agent: SupportAgent,
        action: str,
        message_id: UUID | None,
        metadata: dict[str, object],
    ) -> None:
        await self._deps.audit(
            session,
            AuditEvent(
                action=action,
                actor_type=ActorType.ADMIN,
                actor_user_id=agent.user_id,
                target_type=AUDIT_TARGET,
                target_id=str(message_id) if message_id is not None else None,
                metadata=metadata,
            ),
            agent.context,
        )
