from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.trust import AuditTrail, ContactWorld

from motionile.core.clock import FrozenClock
from motionile.core.errors import ValidationAppError
from motionile.core.ids import new_id
from motionile.core.pagination import CursorCodec
from motionile.modules.audit import AuditContext
from motionile.modules.notifications import Notification
from motionile.modules.notifications.rendering import render_email
from motionile.modules.support.exceptions import ContactMessageHandledError, ContactMessageNotFoundError
from motionile.modules.support.schemas import ContactCreateRequest, ContactMessageQuery, ContactStatusRequest
from motionile.modules.support.service import ContactOrigin, ContactService, SupportAgent, SupportDeps, SupportInbox

NOW = datetime(2026, 11, 4, 9, 0, tzinfo=UTC)
AGENT = SupportAgent(user_id=new_id(), context=AuditContext())
ORIGIN = ContactOrigin(user_id=None, ip="203.0.113.4", user_agent="Firefox/143")


@dataclass
class ScriptedTextScreen:
    hold: bool = False
    error: Exception | None = None
    seen: list[tuple[UUID | None, str]] = field(default_factory=list[tuple[UUID | None, str]])

    async def screen(self, user_id: UUID | None, text: str) -> bool:
        self.seen.append((user_id, text))
        if self.error is not None:
            raise self.error
        return self.hold


def build(
    address: str = "support@motionile.test", screen: ScriptedTextScreen | None = None
) -> tuple[ContactService, SupportInbox, ContactWorld, list[Notification], AuditTrail]:
    world = ContactWorld(FrozenClock(NOW))
    sent: list[Notification] = []
    audit = AuditTrail()
    screen = screen or ScriptedTextScreen()

    async def support_address(session: AsyncSession) -> str:
        del session
        return address

    def send(session: AsyncSession, message: Notification) -> None:
        del session
        sent.append(message)

    deps = SupportDeps(
        contacts=world.store,
        support_address=support_address,
        send=send,
        audit=audit.record,
        clock=world.clock,
        screen=screen,
    )
    return ContactService(deps), SupportInbox(deps), world, sent, audit


def request(body: str = "Hello <b>team</b>") -> ContactCreateRequest:
    return ContactCreateRequest.model_validate(
        {"name": " Asha ", "email": "asha@example.com", "subject": "Billing question", "body": body}
    )


async def test_a_message_is_stored_and_mailed_to_support_with_the_sender_as_reply_to() -> None:
    service, _, world, sent, _ = build()

    receipt = await service.submit(AsyncSession(), request(), ORIGIN)

    assert receipt.status == "received"
    (row,) = world.messages.values()
    assert (row.name, row.ip) == ("Asha", "203.0.113.4")
    (message,) = sent
    assert message.destination == "support@motionile.test"
    assert message.template == "support_message"
    assert message.reply_to == "asha@example.com"
    rendered = render_email(message)
    assert "&lt;b&gt;team&lt;/b&gt;" in rendered.html
    assert "<b>team</b>" not in rendered.html
    assert rendered.reply_to == "asha@example.com"
    assert "Billing question" not in rendered.subject


async def test_without_a_support_address_the_message_is_only_stored() -> None:
    service, _, world, sent, _ = build(address="")

    await service.submit(AsyncSession(), request(), ORIGIN)

    assert len(world.messages) == 1
    assert sent == []


def test_the_form_bounds_every_field() -> None:
    with pytest.raises(ValueError, match="body"):
        ContactCreateRequest.model_validate({"name": "A", "email": "a@example.com", "subject": "S", "body": "x" * 5001})
    with pytest.raises(ValueError, match="extra"):
        ContactCreateRequest.model_validate(
            {"name": "A", "email": "a@example.com", "subject": "S", "body": "b", "userId": "x"}
        )


async def test_agents_list_read_and_mark_messages_with_an_audit_trail() -> None:
    service, inbox, world, _, audit = build()
    await service.submit(AsyncSession(), request(), ORIGIN)
    (row,) = world.messages.values()
    codec = CursorCodec(b"test-secret")

    page = await inbox.page(AsyncSession(), AGENT, ContactMessageQuery(status="new"), codec)
    detail = await inbox.detail(AsyncSession(), AGENT, row.id)
    marked = await inbox.mark(AsyncSession(), AGENT, row.id, ContactStatusRequest(status="spam"))
    again = await inbox.mark(AsyncSession(), AGENT, row.id, ContactStatusRequest(status="spam"))

    assert [item.id for item in page.items] == [row.id]
    assert detail.body == "Hello <b>team</b>"
    assert (marked.status, marked.handled_by, marked.handled_at) == ("spam", AGENT.user_id, NOW)
    assert again.status == "spam"
    assert audit.actions() == ["support.messages.listed", "support.message.read", "support.message.marked"]
    with pytest.raises(ContactMessageHandledError):
        await inbox.mark(AsyncSession(), AGENT, row.id, ContactStatusRequest(status="handled"))
    with pytest.raises(ContactMessageNotFoundError):
        await inbox.detail(AsyncSession(), AGENT, new_id())


async def test_a_held_message_is_stored_but_not_forwarded() -> None:
    screen = ScriptedTextScreen(hold=True)
    service, _, world, sent, _ = build(screen=screen)

    await service.submit(AsyncSession(), request(), ORIGIN)

    assert len(world.messages) == 1
    assert sent == []
    [(_, text)] = screen.seen
    assert text.startswith("Billing question")


async def test_a_refused_message_is_neither_stored_nor_forwarded() -> None:
    screen = ScriptedTextScreen(error=ValidationAppError(code="content_blocked"))
    service, _, world, sent, _ = build(screen=screen)

    with pytest.raises(ValidationAppError):
        await service.submit(AsyncSession(), request(), ORIGIN)

    assert world.messages == {}
    assert sent == []
