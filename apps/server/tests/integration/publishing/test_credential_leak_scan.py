import io
import logging
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

import pytest
import structlog
from structlog.testing import capture_logs
from tests.fakes.platforms import google, linkedin, x
from tests.fakes.platforms.wire import respond, timing_out
from tests.integration.publishing.scenarios import INIT_OPERATIONS, fake_of, rejected, x_rate_limit
from tests.integration.publishing.support import PublishingRig

from motionile.core.logging import configure_logging
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.exceptions import PlatformUnavailableError

WATCHED_ROWS = (
    "SELECT row_to_json(t)::text AS body FROM audit_log t",
    "SELECT row_to_json(t)::text AS body FROM publication_targets t",
    "SELECT row_to_json(t)::text AS body FROM publications t",
    "SELECT row_to_json(t)::text AS body FROM connected_accounts t",
    "SELECT row_to_json(t)::text AS body FROM usage_records t",
    "SELECT row_to_json(t)::text AS body FROM credit_ledger t",
    "SELECT row_to_json(t)::text AS body FROM credit_reservations t",
    "SELECT row_to_json(t)::text AS body FROM platform_specs t",
)


async def run_the_whole_flow(rig: PublishingRig) -> None:
    rig.world.google.faults.inject(google.OP_CHANNELS, respond(503))
    with pytest.raises(PlatformUnavailableError):
        await rig.connect(Platform.YOUTUBE)
    accounts = {platform: await rig.connect(platform) for platform in Platform}
    rig.world.google.faults.inject(INIT_OPERATIONS[Platform.YOUTUBE], respond(503))
    rig.world.devto.faults.inject(INIT_OPERATIONS[Platform.DEVTO], rejected(Platform.DEVTO))
    rig.world.x.faults.inject(x.OP_INITIALIZE, x_rate_limit(120))
    rig.world.linkedin.faults.inject(linkedin.OP_POST, timing_out(), after_effect=True)
    rig.world.graph.faults.inject(
        INIT_OPERATIONS[Platform.INSTAGRAM], respond(400, {"error": {"message": "bad", "code": 100}})
    )
    publication_id = await rig.publish([rig.target(platform, account) for platform, account in accounts.items()])
    await rig.pump(advance=True)
    await rig.accounts.refresh_due_accounts()
    rig.world.graph.credentials.revoke_subject("fb-user-1")
    await rig.accounts.validate_account(rig.owner, accounts[Platform.FACEBOOK].id)
    await rig.view(publication_id)
    for platform in (Platform.YOUTUBE, Platform.DEVTO, Platform.X, Platform.TIKTOK):
        await rig.accounts.disconnect_account(rig.owner, accounts[platform].id)


def found_in(text: str, secrets: Sequence[str]) -> list[str]:
    return [secret for secret in secrets if secret in text]


async def stored_text(rig: PublishingRig) -> str:
    parts: list[str] = []
    for statement in WATCHED_ROWS:
        parts.extend(row["body"] for row in await rig.rows(statement))
    return " ".join(parts)


async def redis_text(rig: PublishingRig) -> str:
    client: Any = rig.resources.redis
    parts: list[str] = []
    async for key in client.scan_iter(count=500):
        kind = await client.type(key)
        if kind == "string":
            parts.append(f"{key} {await client.get(key)}")
        elif kind == "hash":
            parts.append(f"{key} {await client.hgetall(key)}")
        elif kind in {"list", "set", "zset"}:
            parts.append(f"{key} {await client.execute_command('DUMP', key)!r}")
    return " ".join(parts)


def event_text(events: Sequence[Mapping[str, Any]]) -> str:
    return " ".join(repr(event) for event in events)


@pytest.fixture
def production_logging(rig: PublishingRig) -> Iterator[io.BytesIO]:
    previous = structlog.get_config()
    root = logging.getLogger()
    handlers = list(root.handlers)
    level = root.level
    configure_logging(rig.resources.settings)
    sink = io.BytesIO()
    structlog.configure(logger_factory=structlog.BytesLoggerFactory(sink))
    yield sink
    structlog.configure(**previous)
    root.handlers[:] = handlers
    root.setLevel(level)


async def test_no_token_or_key_reaches_the_rendered_logs_or_the_standard_streams(
    rig: PublishingRig,
    production_logging: io.BytesIO,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    await run_the_whole_flow(rig)

    captured = capfd.readouterr()
    rendered = production_logging.getvalue().decode()
    secrets = rig.world.secrets()
    assert len(secrets) >= 30
    assert "publishing.connect_failed" in rendered
    assert found_in(rendered + captured.out + captured.err + caplog.text, secrets) == []


async def test_no_token_or_key_is_in_a_structured_log_event(rig: PublishingRig) -> None:
    with capture_logs() as events:
        await run_the_whole_flow(rig)

    secrets = rig.world.secrets()
    assert any(event.get("event") == "publishing.connect_failed" for event in events)
    assert found_in(event_text(events), secrets) == []


async def test_no_token_or_key_is_stored_in_a_database_row_other_than_the_sealed_credentials(
    rig: PublishingRig,
) -> None:
    await run_the_whole_flow(rig)

    secrets = rig.world.secrets()
    assert found_in(await stored_text(rig), secrets) == []


async def test_no_token_or_key_is_in_redis_in_plain_text(rig: PublishingRig) -> None:
    await run_the_whole_flow(rig)

    secrets = rig.world.secrets()
    assert found_in(await redis_text(rig), secrets) == []


async def test_no_token_or_key_is_in_a_publication_view_a_feed_message_or_a_summary(rig: PublishingRig) -> None:
    accounts = {platform: await rig.connect(platform) for platform in Platform}
    fake_of(rig.world, Platform.DEVTO).faults.inject(INIT_OPERATIONS[Platform.DEVTO], rejected(Platform.DEVTO))
    publication_id = await rig.publish([rig.target(platform, account) for platform, account in accounts.items()])
    await rig.pump(advance=True)

    view = await rig.view(publication_id)

    secrets = rig.world.secrets()
    produced = " ".join(
        [
            view.model_dump_json(),
            " ".join(repr(message) for message in rig.feed.messages),
            " ".join(repr(summary) for summary in rig.notifier.finished_summaries),
        ]
    )
    assert found_in(produced, secrets) == []
    assert len(rig.feed.messages) > 10
