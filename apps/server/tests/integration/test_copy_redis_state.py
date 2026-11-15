import io
from collections.abc import AsyncIterator

import pytest
from redis.asyncio import Redis
from tests.integration.conftest import flush_redis

from motionile.core.config import RedisSettings
from motionile.core.redis import create_redis_client
from motionile.scripts.copy_redis_state import RedisStateSource, RedisStateTarget, copy_security_state

WINDOW_KEY = "mo:ratelimit:auth.login:0:abc"


@pytest.fixture
async def servers(redis_url: str) -> AsyncIterator[tuple[Redis, Redis]]:
    source = create_redis_client(RedisSettings(url=redis_url))
    target = create_redis_client(RedisSettings(url=redis_url.rsplit("/", 1)[0] + "/1"))
    await flush_redis(source)
    await flush_redis(target)
    yield source, target
    await flush_redis(source)
    await flush_redis(target)
    await source.aclose()
    await target.aclose()


async def test_it_copies_the_security_state_with_the_remaining_ttl_and_never_overwrites(
    servers: tuple[Redis, Redis],
) -> None:
    source, target = servers
    await source.set("mo:auth.revoked:family", "1", px=900_000)
    await source.set("mo:users.limit:user", b'{"until":"2026-11-16T00:00:00Z","source":"velocity"}', px=60_000)
    await source.zadd(WINDOW_KEY, {"first": 1731650000000, "second": 1731650000100})
    await source.pexpire(WINDOW_KEY, 60_000)
    await source.set("mo:auth.lockout:persistent", "1")
    await source.set("mo:otp:challenge", "1", px=60_000)
    await source.set("mo:auth.failures:subject", "1", px=60_000)
    await target.set("mo:auth.failures:subject", "4", px=60_000)
    output = io.StringIO()

    reports = await copy_security_state(RedisStateSource(source), RedisStateTarget(target), "mo", output)

    assert await target.get("mo:auth.revoked:family") == b"1"
    assert 0 < await target.pttl("mo:auth.revoked:family") <= 900_000
    assert await target.get("mo:users.limit:user") == b'{"until":"2026-11-16T00:00:00Z","source":"velocity"}'
    assert await target.zcard(WINDOW_KEY) == 2
    assert await target.zscore(WINDOW_KEY, "first") == 1731650000000
    assert await target.zscore(WINDOW_KEY, "second") == 1731650000100
    assert 0 < await target.pttl(WINDOW_KEY) <= 60_000
    assert await target.exists("mo:auth.lockout:persistent", "mo:otp:challenge") == 0
    assert await target.get("mo:auth.failures:subject") == b"4"
    by_namespace = {report.namespace: report for report in reports}
    assert by_namespace["auth.lockout"].without_ttl == 1
    assert by_namespace["auth.failures"].present == 1
    assert by_namespace["ratelimit"].copied == 1

    again = await copy_security_state(RedisStateSource(source), RedisStateTarget(target), "mo", io.StringIO())

    assert sum(report.copied for report in again) == 0
    assert "auth.revoked: copied=1" in output.getvalue()
