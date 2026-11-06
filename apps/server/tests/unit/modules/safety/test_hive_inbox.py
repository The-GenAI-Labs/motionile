from dataclasses import dataclass, field
from datetime import timedelta

import pytest

from motionile.core.redis import RedisKeyBuilder
from motionile.modules.safety import RedisHiveInbox

CORRELATION_ID = "hive-test-correlation-0000000000000000"


@dataclass
class MemoryStore:
    keys: RedisKeyBuilder = field(default_factory=lambda: RedisKeyBuilder("test"))
    values: dict[str, bytes] = field(default_factory=dict[str, bytes])
    ttls: dict[str, timedelta] = field(default_factory=dict[str, timedelta])

    async def set(self, key: str, value: bytes | str, *, ttl: timedelta) -> None:
        self.values[key] = value.encode() if isinstance(value, str) else value
        self.ttls[key] = ttl

    async def take(self, key: str) -> bytes | None:
        self.ttls.pop(key, None)
        return self.values.pop(key, None)

    async def delete(self, key: str) -> None:
        self.values.pop(key, None)
        self.ttls.pop(key, None)


@dataclass
class Clock:
    now: float = 100.0
    sleeps: list[float] = field(default_factory=list[float])

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def inbox_with(store: MemoryStore, clock: Clock) -> RedisHiveInbox:
    return RedisHiveInbox(store, poll_seconds=0.5, sleep=clock.sleep, monotonic=clock.monotonic)


async def test_a_delivery_is_accepted_once_while_a_scan_waits() -> None:
    store = MemoryStore()
    inbox = inbox_with(store, Clock())

    await inbox.expect(CORRELATION_ID, 120)
    assert store.ttls == {f"test:safety.hive_pending:{CORRELATION_ID}": timedelta(seconds=120)}

    assert await inbox.deliver(CORRELATION_ID, b'{"status": []}')
    assert not await inbox.deliver(CORRELATION_ID, b"replayed")
    assert await inbox.receive(CORRELATION_ID, 5.0) == b'{"status": []}'
    assert store.values == {}


async def test_an_unexpected_delivery_is_ignored() -> None:
    store = MemoryStore()

    assert not await inbox_with(store, Clock()).deliver(CORRELATION_ID, b"{}")
    assert store.values == {}


async def test_receive_polls_until_the_timeout() -> None:
    clock = Clock()
    inbox = inbox_with(MemoryStore(), clock)
    await inbox.expect(CORRELATION_ID, 60)

    assert await inbox.receive(CORRELATION_ID, 1.2) is None
    assert clock.sleeps == pytest.approx([0.5, 0.5, 0.2])


async def test_receive_returns_a_result_that_arrives_while_polling() -> None:
    clock = Clock()
    store = MemoryStore()
    inbox = inbox_with(store, clock)
    await inbox.expect(CORRELATION_ID, 60)

    async def arrive(seconds: float) -> None:
        await Clock.sleep(clock, seconds)
        await inbox.deliver(CORRELATION_ID, b"late result")

    poller = RedisHiveInbox(store, poll_seconds=0.5, sleep=arrive, monotonic=clock.monotonic)

    assert await poller.receive(CORRELATION_ID, 10.0) == b"late result"


async def test_discard_removes_the_pending_marker_and_any_result() -> None:
    store = MemoryStore()
    inbox = inbox_with(store, Clock())
    await inbox.expect(CORRELATION_ID, 60)

    await inbox.discard(CORRELATION_ID)

    assert store.values == {}
    assert not await inbox.deliver(CORRELATION_ID, b"{}")


def test_the_poll_interval_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        RedisHiveInbox(MemoryStore(), poll_seconds=0)
