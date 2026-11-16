import json
from collections import deque
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import UUID

from tests.fakes.publications import PublicationRig
from tests.fakes.publishing import USER
from tests.unit.modules.publishing.engine_support import create, funded_rig

from motionile.modules.publishing.domain import Platform, PublicationStatus, TargetStatus
from motionile.modules.publishing.ports import PublicationMessage
from motionile.modules.publishing.publication_schemas import PublicationView
from motionile.modules.publishing.stream import is_settled, stream_publication_events


class ScriptedFeed:
    def __init__(self, messages: list[PublicationMessage | None]) -> None:
        self.messages = deque(messages)

    async def next(self, timeout_seconds: float) -> PublicationMessage | None:
        del timeout_seconds
        return self.messages.popleft() if self.messages else None


class ScriptedEvents:
    def __init__(self, feed: ScriptedFeed) -> None:
        self.feed = feed

    @asynccontextmanager
    async def subscribe(self, publication_id: UUID) -> AsyncGenerator[ScriptedFeed]:
        del publication_id
        yield self.feed


class Source:
    def __init__(
        self, rig: PublicationRig, publication_id: UUID, advance: list[Callable[[], Awaitable[None]] | None]
    ) -> None:
        self.rig = rig
        self.publication_id = publication_id
        self.advance = advance

    async def snapshot(self) -> PublicationView:
        if self.advance:
            step = self.advance.pop(0)
            if step is not None:
                await step()
        return await self.rig.service.get(USER, self.publication_id)


class Lease:
    def __init__(self) -> None:
        self.renewed = 0
        self.released = 0

    async def renew(self) -> bool:
        self.renewed += 1
        return True

    async def release(self) -> None:
        self.released += 1


async def never() -> bool:
    return False


def events_of(frames: list[bytes], kind: str) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for frame in frames:
        text = frame.decode()
        if text.startswith(f"event: {kind}\n"):
            found.append(json.loads(text.split("data: ", 1)[1]))
    return found


async def draft(rig: PublicationRig) -> PublicationView:
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    return await create(rig, job, [account], aspect="16:9")


async def test_the_stream_sends_a_snapshot_then_follows_the_publication_until_it_settles() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    view = await draft(rig)
    message = PublicationMessage("target.published", view.id, "publishing", rig.clock.now(), view.targets[0].id)

    async def finish() -> None:
        await rig.flow.publish(USER, view.id)
        await rig.pump()

    lease = Lease()
    frames = [
        frame
        async for frame in stream_publication_events(
            Source(rig, view.id, [None, finish]),
            ScriptedEvents(ScriptedFeed([message])),
            view.id,
            is_disconnected=never,
            lease=lease,
        )
    ]

    snapshots = events_of(frames, "snapshot")
    assert snapshots[0]["status"] == "draft"
    assert snapshots[-1]["status"] == "completed"
    assert events_of(frames, "publication_event")[0]["type"] == "target.published"
    assert lease.released == 1


async def test_the_stream_ends_at_once_for_a_settled_publication_and_for_unknown_ones() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    view = await draft(rig)
    await rig.flow.cancel(USER, view.id)
    lease = Lease()

    frames = [
        frame
        async for frame in stream_publication_events(
            Source(rig, view.id, []), ScriptedEvents(ScriptedFeed([])), view.id, is_disconnected=never, lease=lease
        )
    ]
    missing = [
        frame
        async for frame in stream_publication_events(
            Source(rig, UUID(int=3), []), ScriptedEvents(ScriptedFeed([])), UUID(int=3), is_disconnected=never
        )
    ]

    assert len(frames) == 1
    assert lease.released == 1
    assert missing == []


async def test_the_stream_sends_heartbeats_renews_the_lease_and_asks_the_client_to_reconnect() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    view = await draft(rig)
    lease = Lease()

    frames = [
        frame
        async for frame in stream_publication_events(
            Source(rig, view.id, []),
            ScriptedEvents(ScriptedFeed([])),
            view.id,
            is_disconnected=never,
            lease=lease,
            heartbeat_seconds=0.0,
            poll_seconds=0.0,
            recheck_seconds=3600.0,
            max_seconds=0.05,
        )
    ]

    assert frames[0].startswith(b"event: snapshot")
    assert b": heartbeat\n\n" in frames
    assert frames[-1] == b"event: reconnect\ndata: {}\n\n"
    assert lease.released == 1


async def test_the_stream_stops_when_the_client_disconnects() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    view = await draft(rig)
    calls = {"count": 0}

    async def disconnected() -> bool:
        calls["count"] += 1
        return calls["count"] > 1

    frames = [
        frame
        async for frame in stream_publication_events(
            Source(rig, view.id, []), ScriptedEvents(ScriptedFeed([])), view.id, is_disconnected=disconnected
        )
    ]

    assert len(frames) == 1


async def test_a_publication_is_settled_only_when_nothing_is_running_or_waiting_for_reconciliation() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    view = await draft(rig)
    running = view.model_copy(update={"status": PublicationStatus.FAILED})
    quiet = running.summary.model_copy(update={"in_flight": 0})
    assert not is_settled(view)
    assert not is_settled(running.model_copy(update={"summary": running.summary.model_copy(update={"in_flight": 1})}))
    target = view.targets[0].model_copy(update={"status": TargetStatus.UNKNOWN, "reconcile_attempts": 0})
    assert not is_settled(running.model_copy(update={"targets": [target]}))
    final = target.model_copy(update={"reconcile_attempts": 2})
    assert is_settled(running.model_copy(update={"summary": quiet, "targets": [final]}))
