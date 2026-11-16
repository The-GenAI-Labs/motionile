import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Final, Protocol
from uuid import UUID

from motionile.modules.publishing.domain import (
    FINAL_PUBLICATION_STATUSES,
    MAX_AUTO_RECONCILES,
    PublicationStatus,
    TargetStatus,
)
from motionile.modules.publishing.exceptions import PublicationNotFoundError
from motionile.modules.publishing.ports import PublicationMessage
from motionile.modules.publishing.publication_events import message_json
from motionile.modules.publishing.publication_schemas import PublicationView

HEARTBEAT_SECONDS: Final = 15.0
POLL_SECONDS: Final = 1.0
RECHECK_SECONDS: Final = 10.0
RENEW_SECONDS: Final = 10.0
MAX_STREAM_SECONDS: Final = 900.0
HEARTBEAT_FRAME: Final = b": heartbeat\n\n"
RECONNECT_FRAME: Final = b"event: reconnect\ndata: {}\n\n"
SNAPSHOT_EVENT: Final = "snapshot"
MESSAGE_EVENT: Final = "publication_event"

type Disconnected = Callable[[], Awaitable[bool]]


class Source(Protocol):
    async def snapshot(self) -> PublicationView: ...


class Feed(Protocol):
    async def next(self, timeout_seconds: float) -> PublicationMessage | None: ...


class Subscribable(Protocol):
    def subscribe(self, publication_id: UUID) -> AbstractAsyncContextManager[Feed]: ...


class Lease(Protocol):
    async def renew(self) -> bool: ...

    async def release(self) -> None: ...


def snapshot_frame(view: PublicationView) -> bytes:
    return f"event: {SNAPSHOT_EVENT}\ndata: {view.model_dump_json(by_alias=True)}\n\n".encode()


def message_frame(message: PublicationMessage) -> bytes:
    return f"event: {MESSAGE_EVENT}\ndata: {message_json(message)}\n\n".encode()


def is_settled(view: PublicationView) -> bool:
    status = view.status
    if status is PublicationStatus.CANCELLED:
        return True
    if status not in FINAL_PUBLICATION_STATUSES:
        return False
    if view.summary.in_flight:
        return False
    return not any(
        target.status is TargetStatus.UNKNOWN and target.reconcile_attempts < MAX_AUTO_RECONCILES
        for target in view.targets
    )


@dataclass(slots=True)
class Step:
    frames: list[bytes] = field(default_factory=list[bytes])
    ended: bool = False


@dataclass(frozen=True, slots=True)
class Timing:
    heartbeat_seconds: float = HEARTBEAT_SECONDS
    recheck_seconds: float = RECHECK_SECONDS


class Follower:
    def __init__(self, source: Source, lease: Lease | None, shown: str, timing: Timing, started: float) -> None:
        self._source = source
        self._lease = lease
        self._shown = shown
        self._timing = timing
        self.started = started
        self._last_sent = self._last_checked = self._last_renewed = started

    async def maintain(self, now: float) -> None:
        if self._lease is not None and now - self._last_renewed >= RENEW_SECONDS:
            self._last_renewed = now
            await self._lease.renew()

    async def tick(self, message: PublicationMessage | None, now: float) -> Step:
        step = Step()
        if message is not None:
            self._last_sent = now
            step.frames.append(message_frame(message))
        if message is not None or now - self._last_checked >= self._timing.recheck_seconds:
            self._last_checked = now
            await self._resync(step, now)
        if not step.ended and not step.frames and now - self._last_sent >= self._timing.heartbeat_seconds:
            self._last_sent = now
            step.frames.append(HEARTBEAT_FRAME)
        return step

    async def _resync(self, step: Step, now: float) -> None:
        try:
            current = await self._source.snapshot()
        except PublicationNotFoundError:
            step.ended = True
            return
        serialized = current.model_dump_json()
        if serialized != self._shown:
            self._shown = serialized
            self._last_sent = now
            step.frames.append(snapshot_frame(current))
        step.ended = is_settled(current)


async def stream_publication_events(  # noqa: PLR0913
    source: Source,
    events: Subscribable,
    publication_id: UUID,
    *,
    is_disconnected: Disconnected,
    lease: Lease | None = None,
    heartbeat_seconds: float = HEARTBEAT_SECONDS,
    poll_seconds: float = POLL_SECONDS,
    recheck_seconds: float = RECHECK_SECONDS,
    max_seconds: float = MAX_STREAM_SECONDS,
) -> AsyncGenerator[bytes]:
    try:
        async with events.subscribe(publication_id) as feed:
            try:
                current = await source.snapshot()
            except PublicationNotFoundError:
                return
            yield snapshot_frame(current)
            if is_settled(current):
                return
            loop = asyncio.get_running_loop()
            follower = Follower(
                source,
                lease,
                current.model_dump_json(),
                Timing(heartbeat_seconds, recheck_seconds),
                loop.time(),
            )
            while not await is_disconnected():
                if loop.time() - follower.started >= max_seconds:
                    yield RECONNECT_FRAME
                    return
                message = await feed.next(poll_seconds)
                now = loop.time()
                await follower.maintain(now)
                step = await follower.tick(message, now)
                for frame in step.frames:
                    yield frame
                if step.ended:
                    return
    finally:
        if lease is not None:
            await lease.release()
