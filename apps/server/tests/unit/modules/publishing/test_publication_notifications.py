from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.publishing import USER, PublishingWorld

from motionile.core.events import event_bus
from motionile.modules.notifications import Notification
from motionile.modules.notifications.rendering import render_email
from motionile.modules.publishing import AccountNeedsReconnect
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.notify import STATUS_LABELS, line_value
from motionile.modules.publishing.subscribers import SUBSCRIPTION_NAME, ReconnectMailer


class RecordingNotifier:
    def __init__(self) -> None:
        self.calls: list[tuple[UUID, UUID, Platform]] = []

    async def reconnect(self, session: AsyncSession, user_id: UUID, account_id: UUID, platform: Platform) -> None:
        del session
        self.calls.append((user_id, account_id, platform))


def test_the_summary_email_lists_each_platform_with_its_link_and_carries_no_security_notice() -> None:
    message = Notification(
        destination="owner@example.com",
        channel="email",
        template="publication_summary",
        link="https://motionile.test/publications/1",
        context={
            "result": STATUS_LABELS["partially_failed"],
            "youtube": line_value("published", "https://y.example/1"),
        },
    )

    rendered = render_email(message)

    assert rendered.subject == "Your publication finished · Motionile"
    assert "Youtube: published https://y.example/1" in rendered.text
    assert "https://motionile.test/publications/1" in rendered.text
    assert "did not request" not in rendered.text


def test_a_long_link_is_cut_to_the_context_limit() -> None:
    assert len(line_value("published", "https://example.com/" + "a" * 500)) == 200
    assert line_value("failed", None) == "failed"


def test_the_reconnect_email_names_the_platform_and_links_to_the_connections_page() -> None:
    rendered = render_email(
        Notification(
            destination="owner@example.com",
            channel="email",
            template="account_reconnect",
            link="https://motionile.test/settings/connections?reconnect=youtube",
            context={"platform": "youtube"},
        )
    )

    assert rendered.subject == "Reconnect your account · Motionile"
    assert "settings/connections?reconnect=youtube" in rendered.text


async def test_the_reconnect_event_reaches_the_notifier_and_the_subscription_runs_as_a_task() -> None:
    world = PublishingWorld()
    notifier = RecordingNotifier()
    account = UUID(int=7)

    await ReconnectMailer(world.transaction, notifier).handle(
        AccountNeedsReconnect(user_id=USER, account_id=account, platform="youtube", status="expired")
    )

    assert notifier.calls == [(USER, account, Platform.YOUTUBE)]
    subscription = next(
        item for item in event_bus.subscriptions_for(AccountNeedsReconnect) if item.name == SUBSCRIPTION_NAME
    )
    assert subscription.run_as_task
