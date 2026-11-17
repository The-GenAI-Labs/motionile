import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

from motionile.modules.media import StreamLease
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.schemas import AssetView, ExportView
from motionile.modules.studio.streams import stream_assets, stream_export, stream_turn

EXPORT_ID = UUID("018f0000-0000-7000-8000-00000000a001")
PROJECT_ID = UUID("018f0000-0000-7000-8000-00000000a002")
ASSET_ID = UUID("018f0000-0000-7000-8000-00000000a003")
STAMP = datetime(2026, 11, 17, tzinfo=UTC)


class FakeSubscription:
    def __init__(self, messages: list[dict[str, object] | None]) -> None:
        self._messages = messages

    async def next(self, timeout_seconds: float) -> dict[str, object] | None:
        del timeout_seconds
        return self._messages.pop(0) if self._messages else None


class FakeEvents:
    def __init__(self, messages: list[dict[str, object] | None]) -> None:
        self.messages = messages
        self.channels: list[str] = []

    def export_channel(self, export_id: UUID) -> str:
        return f"export:{export_id}"

    def assets_channel(self, project_id: UUID) -> str:
        return f"assets:{project_id}"

    @asynccontextmanager
    async def subscribe(self, channel: str) -> AsyncGenerator[FakeSubscription]:
        self.channels.append(channel)
        yield FakeSubscription(self.messages)


class FakeLease:
    def __init__(self) -> None:
        self.renewed = 0
        self.released = False

    async def renew(self) -> bool:
        self.renewed += 1
        return True

    async def release(self) -> None:
        self.released = True


class Disconnects:
    def __init__(self, after: int) -> None:
        self._remaining = after

    async def __call__(self) -> bool:
        self._remaining -= 1
        return self._remaining < 0


def export_view(status: str, progress: int) -> ExportView:
    return ExportView.model_validate(
        {
            "id": EXPORT_ID,
            "projectId": PROJECT_ID,
            "projectVersion": 3,
            "status": status,
            "progress": progress,
            "resolution": "720p",
            "width": 1280,
            "height": 720,
            "durationMs": 5000,
            "creditsEstimated": 3,
            "creditsReserved": 3,
            "contentCredentials": {"status": "unsigned"},
            "createdAt": STAMP,
            "updatedAt": STAMP,
        }
    )


def asset_view(status: str) -> AssetView:
    return AssetView.model_validate(
        {
            "id": ASSET_ID,
            "kind": "video",
            "source": "upload",
            "status": status,
            "label": "clip.mp4",
            "durationMs": 5000,
            "width": 1280,
            "height": 720,
            "hasAudio": True,
            "transcript": "none",
            "thumbnailCount": 0,
            "createdAt": STAMP,
            "updatedAt": STAMP,
        }
    )


def frames(chunks: list[bytes]) -> list[tuple[str, Any]]:
    parsed: list[tuple[str, Any]] = []
    for chunk in chunks:
        lines = chunk.decode().strip().split("\n")
        if lines[0].startswith(":"):
            parsed.append(("heartbeat", None))
            continue
        parsed.append((lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))))
    return parsed


async def collect(stream: AsyncGenerator[bytes]) -> list[bytes]:
    return [chunk async for chunk in stream]


async def test_an_export_stream_ends_after_the_terminal_progress_frame() -> None:
    events = FakeEvents([None, {"exportId": str(EXPORT_ID)}])
    lease = FakeLease()
    views = [export_view("encoding", 40), export_view("completed", 100)]

    async def snapshot() -> ExportView:
        return views.pop(0)

    chunks = await collect(
        stream_export(
            cast("StudioEvents", events),
            EXPORT_ID,
            snapshot,
            cast("StreamLease", lease),
            is_disconnected=Disconnects(10),
            poll_seconds=0,
            recheck_seconds=3600,
            heartbeat_seconds=3600,
        )
    )

    assert [(name, body["status"]) for name, body in frames(chunks)] == [
        ("snapshot", "encoding"),
        ("progress", "completed"),
    ]
    assert events.channels == [f"export:{EXPORT_ID}"]
    assert lease.renewed == 1
    assert lease.released


async def test_a_finished_export_only_sends_its_snapshot() -> None:
    lease = FakeLease()

    async def snapshot() -> ExportView:
        return export_view("failed", 10)

    chunks = await collect(
        stream_export(
            cast("StudioEvents", FakeEvents([])),
            EXPORT_ID,
            snapshot,
            cast("StreamLease", lease),
            is_disconnected=Disconnects(10),
        )
    )

    assert [name for name, _ in frames(chunks)] == ["snapshot"]
    assert lease.released


async def test_an_asset_stream_sends_changes_removals_and_periodic_snapshots() -> None:
    events = FakeEvents([{"assetId": str(ASSET_ID)}, {"assetId": str(PROJECT_ID)}, None])
    lease = FakeLease()
    snapshots = [[asset_view("processing")], [asset_view("ready")], [asset_view("ready")], [asset_view("ready")]]

    async def snapshot() -> list[AssetView]:
        return snapshots.pop(0)

    chunks = await collect(
        stream_assets(
            cast("StudioEvents", events),
            PROJECT_ID,
            snapshot,
            cast("StreamLease", lease),
            is_disconnected=Disconnects(3),
            poll_seconds=0,
            recheck_seconds=0,
            heartbeat_seconds=3600,
        )
    )

    parsed = frames(chunks)
    assert parsed[0] == ("snapshot", {"assets": [asset_view("processing").model_dump(mode="json", by_alias=True)]})
    assert parsed[1][0] == "asset"
    assert parsed[1][1]["status"] == "ready"
    assert parsed[2] == ("asset_removed", {"assetId": str(PROJECT_ID)})
    assert parsed[3][0] == "snapshot"
    assert lease.renewed == 1
    assert lease.released


async def test_a_turn_stream_relays_the_events_the_turn_emits() -> None:
    lease = FakeLease()

    async def run(emit: Any) -> None:
        await emit("turn.started", {"turnId": "t"})
        await emit("turn.completed", {"turnId": "t", "reply": "Done"})

    chunks = await collect(stream_turn(run, cast("StreamLease", lease)))

    assert [name for name, _ in frames(chunks)] == ["turn.started", "turn.completed"]
    assert lease.released


async def test_a_heartbeat_renews_the_export_stream_slot() -> None:
    lease = FakeLease()

    async def snapshot() -> ExportView:
        return export_view("encoding", 40)

    chunks = await collect(
        stream_export(
            cast("StudioEvents", FakeEvents([None, None])),
            EXPORT_ID,
            snapshot,
            cast("StreamLease", lease),
            is_disconnected=Disconnects(2),
            poll_seconds=0,
            recheck_seconds=3600,
            heartbeat_seconds=0,
        )
    )

    assert frames(chunks)[1:] == [("heartbeat", None), ("heartbeat", None)]
    assert lease.renewed == 2


async def test_a_completed_but_undelivered_export_keeps_the_stream_open() -> None:
    lease = FakeLease()
    delivered = export_view("completed", 100).model_copy(update={"delivered_at": STAMP})
    views = [export_view("completed", 100), delivered]

    async def snapshot() -> ExportView:
        return views.pop(0)

    chunks = await collect(
        stream_export(
            cast("StudioEvents", FakeEvents([{"exportId": str(EXPORT_ID)}])),
            EXPORT_ID,
            snapshot,
            cast("StreamLease", lease),
            is_disconnected=Disconnects(5),
            poll_seconds=0,
            recheck_seconds=3600,
            heartbeat_seconds=3600,
        )
    )

    assert [name for name, _ in frames(chunks)] == ["snapshot", "progress"]
    assert frames(chunks)[1][1]["deliveredAt"] is not None


async def test_a_turn_keeps_its_slot_until_the_turn_finishes_even_after_the_client_leaves() -> None:
    lease = FakeLease()
    finish = asyncio.Event()

    async def run(emit: Any) -> None:
        await emit("turn.started", {"turnId": "t"})
        await finish.wait()
        await emit("turn.completed", {"turnId": "t"})

    stream = stream_turn(run, cast("StreamLease", lease), heartbeat_seconds=0.01)
    first = await anext(stream)
    await stream.aclose()
    await asyncio.sleep(0.05)

    assert frames([first])[0][0] == "turn.started"
    assert not lease.released
    assert lease.renewed >= 1
    finish.set()
    await asyncio.sleep(0.02)
    assert lease.released
