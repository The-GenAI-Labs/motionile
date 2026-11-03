from datetime import timedelta

import pytest
from redis.asyncio import Redis

from motionile.core.ids import new_id
from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.ports import ThrottleLimits
from motionile.modules.publishing.throttle import RedisThrottle


@pytest.fixture
def throttle(redis_client: Redis, redis_keys: RedisKeyBuilder) -> RedisThrottle:
    return RedisThrottle(RedisStore(redis_client, redis_keys))


async def test_the_platform_hourly_limit_is_shared_by_every_account(throttle: RedisThrottle) -> None:
    limits = ThrottleLimits(per_hour=2, per_day=None, account_per_day=None)

    first = await throttle.admit(Platform.X, new_id(), limits)
    second = await throttle.admit(Platform.X, new_id(), limits)
    third = await throttle.admit(Platform.X, new_id(), limits)
    other_platform = await throttle.admit(Platform.THREADS, new_id(), limits)

    assert (first.allowed, second.allowed, third.allowed, other_platform.allowed) == (True, True, False, True)
    assert timedelta(seconds=1) <= third.wait <= timedelta(hours=1)


async def test_the_account_daily_limit_applies_per_account(throttle: RedisThrottle) -> None:
    limits = ThrottleLimits(per_hour=100, per_day=None, account_per_day=1)
    account = new_id()

    first = await throttle.admit(Platform.INSTAGRAM, account, limits)
    again = await throttle.admit(Platform.INSTAGRAM, account, limits)
    neighbour = await throttle.admit(Platform.INSTAGRAM, new_id(), limits)

    assert (first.allowed, again.allowed, neighbour.allowed) == (True, False, True)
    assert again.wait > timedelta(hours=1)


async def test_a_denied_request_consumes_no_capacity_in_any_window(throttle: RedisThrottle) -> None:
    limits = ThrottleLimits(per_hour=5, per_day=1, account_per_day=None)

    allowed = await throttle.admit(Platform.YOUTUBE, new_id(), limits)
    denied = [await throttle.admit(Platform.YOUTUBE, new_id(), limits) for _ in range(3)]
    roomy = await throttle.admit(
        Platform.YOUTUBE, new_id(), ThrottleLimits(per_hour=5, per_day=None, account_per_day=None)
    )

    assert allowed.allowed
    assert not any(item.allowed for item in denied)
    assert roomy.allowed
