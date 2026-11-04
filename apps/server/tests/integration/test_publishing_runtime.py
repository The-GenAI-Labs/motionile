from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.modules.platform import FeatureFlag
from motionile.modules.publishing.repository import SqlPublishingRepository
from motionile.modules.publishing.runtime import PlatformFlagGate, PlatformPublishingRuntime


async def insert_users(session: AsyncSession, *user_ids: UUID) -> None:
    for user_id in user_ids:
        await session.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": user_id})


async def enable_flag(session: AsyncSession, key: str, *, rollout: int, rules: list[dict[str, object]]) -> None:
    flag = await session.get(FeatureFlag, key)
    assert flag is not None
    flag.enabled = True
    flag.rollout_percentage = rollout
    flag.rules = rules
    await session.flush()


async def test_a_missing_or_disabled_flag_is_off(resources: Resources, rolled_back_session: AsyncSession) -> None:
    gate = PlatformFlagGate(resources.redis_store)
    user_id = new_id()
    await insert_users(rolled_back_session, user_id)

    assert await gate.is_enabled(rolled_back_session, user_id, "publishing.absent") is False
    await SqlPublishingRepository(rolled_back_session).ensure_flag("publishing.youtube", "Allow YouTube")
    assert await gate.is_enabled(rolled_back_session, user_id, "publishing.youtube") is False


@pytest.mark.parametrize(("rollout", "expected"), [(100, True), (0, False)])
async def test_an_enabled_flag_follows_its_rollout(
    resources: Resources, rolled_back_session: AsyncSession, rollout: int, expected: bool
) -> None:
    gate = PlatformFlagGate(resources.redis_store)
    user_id = new_id()
    await insert_users(rolled_back_session, user_id)
    await SqlPublishingRepository(rolled_back_session).ensure_flag("publishing.x", "Allow X")
    await enable_flag(rolled_back_session, "publishing.x", rollout=rollout, rules=[])

    assert await gate.is_enabled(rolled_back_session, user_id, "publishing.x") is expected


async def test_a_user_rule_turns_a_flag_on_for_one_user_only(
    resources: Resources, rolled_back_session: AsyncSession
) -> None:
    gate = PlatformFlagGate(resources.redis_store)
    allowed = new_id()
    other = new_id()
    await insert_users(rolled_back_session, allowed, other)
    await SqlPublishingRepository(rolled_back_session).ensure_flag("publishing.tiktok", "Allow TikTok")
    await enable_flag(
        rolled_back_session, "publishing.tiktok", rollout=0, rules=[{"kind": "user", "values": [str(allowed)]}]
    )

    assert await gate.is_enabled(rolled_back_session, allowed, "publishing.tiktok") is True
    assert await gate.is_enabled(rolled_back_session, other, "publishing.tiktok") is False


async def test_the_refresh_lead_comes_from_the_runtime_settings(
    resources: Resources, rolled_back_session: AsyncSession
) -> None:
    runtime = PlatformPublishingRuntime(resources.redis_store)

    assert await runtime.refresh_lead(rolled_back_session) == timedelta(minutes=60)
