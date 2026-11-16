from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.trust import AuditTrail

from motionile.core.clock import FrozenClock
from motionile.core.errors import ConflictError
from motionile.core.ids import new_id
from motionile.modules.retention import (
    DELETE_RULES,
    SCRUB_RULES,
    DeleteRule,
    RetentionDeps,
    RetentionService,
    ScrubRule,
)
from motionile.modules.retention.repository import delete_statement, scrub_statement
from motionile.modules.retention.rules import BATCH_SIZE

NOW = datetime(2026, 11, 4, 2, 40, tzinfo=UTC)
RULES = {rule.name: rule for rule in DELETE_RULES}


def compiled(rule: DeleteRule) -> str:
    statement = delete_statement(rule, NOW)
    return str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def scrubbed(rule: ScrubRule) -> str:
    statement = scrub_statement(rule, NOW)
    return str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


EXPECTED: dict[str, tuple[str, ...]] = {
    "sessions": ("sessions.absolute_expires_at < '2026-10-05", "sessions.revoked_at < '2026-10-05"),
    "idempotency_records": (
        "idempotency_records.expires_at < '2026-11-04 02:40:00",
        "idempotency_records.locked_until < '2026-11-04 01:40:00",
        "idempotency_records.status = 'in_progress'",
    ),
    "job_events": ("job_events.created_at < '2026-08-06",),
    "webhook_events": ("webhook_events.received_at < '2018-",),
    "share_links": (
        "share_links.blocked_at IS NULL",
        "share_links.expires_at < '2026-10-05",
        "share_links.revoked_at < '2026-10-05",
    ),
    "content_reports": ("content_reports.status != 'open'", "content_reports.handled_at < '2024-11-04"),
    "contact_messages": ("contact_messages.created_at < '2024-11-04",),
    "eval_runs": ("coalesce(eval_runs.finished_at, eval_runs.started_at) < '2025-11-04", "active_version_id"),
    "safety_reviews": (
        "safety_reviews.status != 'open'",
        "safety_reviews.resolved_at < '2025-09-30",
        "safety_reviews.legal_hold_until IS NULL OR safety_reviews.legal_hold_until <= '2026-11-04 02:40:00",
    ),
    "moderation_events_allowed": (
        "moderation_events.decision = 'allow'",
        "moderation_events.created_at < '2026-08-06",
        "NOT (EXISTS (SELECT",
        "safety_reviews.status = 'open'",
        "safety_reviews.resolved_at >= '2025-09-30",
        "safety_reviews.legal_hold_until <= '2026-11-04 02:40:00",
    ),
    "moderation_events_flagged": (
        "moderation_events.decision IN ('review', 'block')",
        "moderation_events.created_at < '2025-09-30",
        "NOT (EXISTS (SELECT",
        "safety_reviews.event_id = moderation_events.id",
        "safety_reviews.legal_hold_until <= '2026-11-04 02:40:00",
    ),
}


def test_every_rule_has_an_expectation() -> None:
    assert set(RULES) == set(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_each_rule_deletes_in_bounded_batches_from_the_frozen_clock(name: str) -> None:
    sql = compiled(RULES[name])

    assert f"LIMIT {BATCH_SIZE}" in sql
    for fragment in EXPECTED[name]:
        assert fragment in sql, (name, fragment, sql)


def test_only_append_only_tables_are_purged_through_an_owner_function() -> None:
    assert [rule.name for rule in DELETE_RULES if rule.owner_purge is not None] == [
        "job_events",
        "moderation_events_allowed",
        "moderation_events_flagged",
    ]


def test_resolved_reviews_are_purged_before_the_events_they_point_at() -> None:
    names = [rule.name for rule in DELETE_RULES]

    assert names.index("safety_reviews") < names.index("moderation_events_flagged")


def test_webhook_payloads_of_finished_events_are_emptied_after_ninety_days() -> None:
    (rule,) = SCRUB_RULES
    sql = scrubbed(rule)

    assert "webhook_events.received_at < '2026-08-06" in sql
    assert "webhook_events.status IN ('processed', 'ignored')" in sql
    assert "SET payload=jsonb_build_object()" in sql


@dataclass
class Store:
    remaining: dict[str, int]
    jobs: list[tuple[UUID, UUID]] = field(default_factory=list[tuple[UUID, UUID]])
    assets: list[tuple[UUID, UUID | None]] = field(default_factory=list[tuple[UUID, UUID | None]])
    renders: list[tuple[UUID, UUID]] = field(default_factory=list[tuple[UUID, UUID]])
    cutoffs: dict[str, datetime] = field(default_factory=dict[str, datetime])

    async def delete_batch(self, rule: DeleteRule, now: datetime) -> int:
        del now
        removed = min(self.remaining.get(rule.name, 0), BATCH_SIZE)
        self.remaining[rule.name] = self.remaining.get(rule.name, 0) - removed
        return removed

    async def scrub_batch(self, rule: ScrubRule, now: datetime) -> int:
        del rule, now
        return 0

    async def released_jobs(self, before: datetime, limit: int) -> list[tuple[UUID, UUID]]:
        self.cutoffs["jobs"] = before
        return self.jobs[:limit]

    async def stale_pending_assets(self, before: datetime, limit: int) -> list[tuple[UUID, UUID | None]]:
        self.cutoffs["assets"] = before
        return self.assets[:limit]

    async def finished_testbed_renders(self, before: datetime, limit: int) -> list[tuple[UUID, UUID]]:
        self.cutoffs["renders"] = before
        return self.renders[:limit]


@asynccontextmanager
async def transaction() -> AsyncGenerator[AsyncSession]:
    async with AsyncSession() as session:
        yield session


async def test_the_service_repeats_full_batches_sweeps_owned_rows_and_audits_once() -> None:
    store = Store({"job_events": BATCH_SIZE * 2 + 7})
    held = new_id()
    store.jobs = [(new_id(), new_id()), (held, new_id())]
    store.assets = [(new_id(), None)]
    store.renders = [(new_id(), new_id())]
    deleted: list[str] = []

    async def delete_job(session: AsyncSession, user_id: UUID, job_id: UUID) -> None:
        del session, user_id
        if job_id == held:
            raise ConflictError(code="job_publication_pending")
        deleted.append("job")

    async def delete_asset(session: AsyncSession, owner: UUID | None, asset_id: UUID) -> None:
        del session, owner, asset_id
        deleted.append("asset")

    async def delete_render(session: AsyncSession, owner: UUID, render_id: UUID) -> None:
        del session, owner, render_id
        deleted.append("render")

    audit = AuditTrail()
    service = RetentionService(
        RetentionDeps(
            transaction=transaction,
            store=lambda _session: store,
            clock=FrozenClock(NOW),
            delete_job=delete_job,
            delete_asset=delete_asset,
            delete_render=delete_render,
            audit=audit.record,
        )
    )

    report = await service.run()

    assert report.counts["job_events"] == BATCH_SIZE * 2 + 7
    assert report.counts["jobs"] == 1
    assert report.skipped == {"jobs": 1}
    assert report.counts["pending_assets"] == 1
    assert report.counts["testbed_renders"] == 1
    assert sorted(deleted) == ["asset", "job", "render"]
    assert store.cutoffs["jobs"] == datetime(2026, 5, 8, 2, 40, tzinfo=UTC)
    assert store.cutoffs["assets"] == datetime(2026, 11, 3, 2, 40, tzinfo=UTC)
    assert store.cutoffs["renders"] == datetime(2026, 10, 21, 2, 40, tzinfo=UTC)
    (event,) = audit.events
    assert event.action == "retention.purged"
    assert event.metadata["counts"]["job_events"] == BATCH_SIZE * 2 + 7
