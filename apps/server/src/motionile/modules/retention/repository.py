from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import Delete, Update, delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.job_options import JobStatus
from motionile.modules.billing import WebhookEvent
from motionile.modules.generation import Job
from motionile.modules.media import Asset, Render
from motionile.modules.retention.rules import BATCH_SIZE, DeleteRule, ScrubRule

ALLOW_PURGE: Final = text("SET LOCAL motionile.allow_purge = 'on'")
RELEASED_JOB_STATUSES: Final = (JobStatus.FAILED.value, JobStatus.CANCELLED.value)


def delete_statement(rule: DeleteRule, now: datetime, batch: int = BATCH_SIZE) -> Delete:
    model = rule.model
    candidates = select(model.id).where(rule.condition(now)).limit(batch)
    return delete(model).where(model.id.in_(candidates.scalar_subquery()))


def scrub_statement(rule: ScrubRule, now: datetime, batch: int = BATCH_SIZE) -> Update:
    candidates = select(WebhookEvent.id).where(rule.condition(now)).limit(batch)
    return (
        update(WebhookEvent)
        .where(WebhookEvent.id.in_(candidates.scalar_subquery()))
        .values(payload=func.jsonb_build_object())
    )


class SqlRetentionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def delete_batch(self, rule: DeleteRule, now: datetime) -> int:
        if rule.allow_purge:
            await self.session.execute(ALLOW_PURGE)
        result = await self.session.execute(delete_statement(rule, now))
        return int(getattr(result, "rowcount", 0) or 0)

    async def scrub_batch(self, rule: ScrubRule, now: datetime) -> int:
        result = await self.session.execute(scrub_statement(rule, now))
        return int(getattr(result, "rowcount", 0) or 0)

    async def released_jobs(self, before: datetime, limit: int) -> list[tuple[UUID, UUID]]:
        statement = (
            select(Job.id, Job.user_id)
            .where(Job.status.in_(RELEASED_JOB_STATUSES), Job.created_at < before)
            .order_by(Job.created_at, Job.id)
            .limit(limit)
        )
        return [(job_id, user_id) for job_id, user_id in (await self.session.execute(statement)).tuples()]

    async def stale_pending_assets(self, before: datetime, limit: int) -> list[tuple[UUID, UUID | None]]:
        statement = (
            select(Asset.id, Asset.owner_user_id)
            .where(Asset.status == "pending", Asset.created_at < before)
            .order_by(Asset.created_at, Asset.id)
            .limit(limit)
        )
        return [(asset_id, owner) for asset_id, owner in (await self.session.execute(statement)).tuples()]

    async def finished_testbed_renders(self, before: datetime, limit: int) -> list[tuple[UUID, UUID]]:
        statement = (
            select(Render.id, Render.owner_user_id)
            .where(Render.source == "testbed", Render.completed_at < before)
            .order_by(Render.completed_at, Render.id)
            .limit(limit)
        )
        return [(render_id, owner) for render_id, owner in (await self.session.execute(statement)).tuples()]
