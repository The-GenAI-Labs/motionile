from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.safety_core import SafetyHarness

from motionile.core.db import Database
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.modules.safety import SafetyService
from motionile.modules.safety.factory import CreditsUsageSink
from motionile.modules.safety.repository import SqlSafetyRepository
from motionile.modules.users import User


async def make_user(session: AsyncSession, name: str = "Safety") -> UUID:
    user_id = new_id()
    session.add(User(id=user_id, name=name, status="active"))
    await session.flush()
    return user_id


async def committed_user(database: Database, name: str = "Safety") -> UUID:
    async with database.transaction() as session:
        return await make_user(session, name)


def database_service(harness: SafetyHarness, resources: Resources) -> SafetyService:
    deps = replace(
        harness.deps(),
        transaction=resources.database.transaction,
        store=SqlSafetyRepository,
        usage=CreditsUsageSink(),
        publish=resources.events.publish_after_commit,
    )
    return SafetyService(deps)


async def purge_safety_data(database: Database, user_ids: Sequence[UUID], *, delete_users: bool = False) -> None:
    ids = {"ids": list(user_ids)}
    async with database.transaction() as session:
        await session.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        await session.execute(text("DELETE FROM usage_records WHERE user_id = ANY(:ids)"), ids)
        await session.execute(text("DELETE FROM moderation_events WHERE user_id = ANY(:ids) OR user_id IS NULL"), ids)
        await session.execute(text("DELETE FROM audit_log WHERE action LIKE 'safety.%' OR action = 'users.suspend'"))
        if delete_users:
            await session.execute(text("DELETE FROM users WHERE id = ANY(:ids)"), ids)


def utc(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, tzinfo=UTC)
