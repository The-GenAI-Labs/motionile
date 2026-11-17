import asyncio
import contextlib
import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any, Final
from uuid import UUID

import anyio

from motionile.modules.media import StreamLease
from motionile.modules.studio.domain import ExportStatus, is_terminal
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.schemas import AssetView, ExportView

HEARTBEAT_SECONDS: Final = 15.0
POLL_SECONDS: Final = 1.0
RECHECK_SECONDS: Final = 10.0
HEARTBEAT_FRAME: Final = b": heartbeat\n\n"
RUNNING_TURNS: Final[set[asyncio.Task[None]]] = set()

type Disconnected = Callable[[], Awaitable[bool]]
type ExportSnapshot = Callable[[], Awaitable[ExportView]]
type AssetSnapshot = Callable[[], Awaitable[list[AssetView]]]


def sse_frame(event: str, payload: Any) -> bytes:
    return f"event: {event}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n".encode()


def export_payload(view: ExportView) -> dict[str, Any]:
    return view.model_dump(mode="json", by_alias=True)


def settled(view: ExportView) -> bool:
    return is_terminal(view.status) and (view.status is not ExportStatus.COMPLETED or view.delivered_at is not None)


def assets_frame(assets: list[AssetView]) -> bytes:
    return sse_frame("snapshot", {"assets": [asset.model_dump(mode="json", by_alias=True) for asset in assets]})


async def stream_export(  # noqa: PLR0913
    events: StudioEvents,
    export_id: UUID,
    snapshot: ExportSnapshot,
    lease: StreamLease,
    *,
    is_disconnected: Disconnected,
    poll_seconds: float = POLL_SECONDS,
    recheck_seconds: float = RECHECK_SECONDS,
    heartbeat_seconds: float = HEARTBEAT_SECONDS,
) -> AsyncGenerator[bytes]:
    try:
        async with events.subscribe(events.export_channel(export_id)) as subscription:
            view = await snapshot()
            yield sse_frame("snapshot", export_payload(view))
            if settled(view):
                return
            loop = asyncio.get_running_loop()
            last_sent = last_checked = loop.time()
            while not await is_disconnected():
                message = await subscription.next(poll_seconds)
                now = loop.time()
                if message is not None or now - last_checked >= recheck_seconds:
                    last_checked = now
                    await lease.renew()
                    view = await snapshot()
                    yield sse_frame("progress", export_payload(view))
                    last_sent = now
                    if settled(view):
                        return
                    continue
                if now - last_sent >= heartbeat_seconds:
                    last_sent = now
                    await lease.renew()
                    yield HEARTBEAT_FRAME
    finally:
        await lease.release()


async def stream_assets(  # noqa: PLR0913
    events: StudioEvents,
    project_id: UUID,
    snapshot: AssetSnapshot,
    lease: StreamLease,
    *,
    is_disconnected: Disconnected,
    poll_seconds: float = POLL_SECONDS,
    recheck_seconds: float = RECHECK_SECONDS,
    heartbeat_seconds: float = HEARTBEAT_SECONDS,
) -> AsyncGenerator[bytes]:
    try:
        async with events.subscribe(events.assets_channel(project_id)) as subscription:
            yield assets_frame(await snapshot())
            loop = asyncio.get_running_loop()
            last_sent = last_checked = loop.time()
            while not await is_disconnected():
                message = await subscription.next(poll_seconds)
                now = loop.time()
                if message is not None:
                    current = {str(asset.id): asset for asset in await snapshot()}
                    changed = current.get(str(message.get("assetId")))
                    if changed is not None:
                        yield sse_frame("asset", changed.model_dump(mode="json", by_alias=True))
                    else:
                        yield sse_frame("asset_removed", {"assetId": message.get("assetId")})
                    last_sent = now
                    continue
                if now - last_checked >= recheck_seconds:
                    last_checked = last_sent = now
                    await lease.renew()
                    yield assets_frame(await snapshot())
                    continue
                if now - last_sent >= heartbeat_seconds:
                    last_sent = now
                    await lease.renew()
                    yield HEARTBEAT_FRAME
    finally:
        await lease.release()


async def keep_leased(lease: StreamLease, interval_seconds: float) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        await lease.renew()


async def stream_turn(
    run: Callable[[Callable[[str, dict[str, Any]], Awaitable[None]]], Awaitable[None]],
    lease: StreamLease,
    *,
    heartbeat_seconds: float = HEARTBEAT_SECONDS,
) -> AsyncGenerator[bytes]:
    queue: asyncio.Queue[bytes | None] = asyncio.Queue()

    async def emit(event: str, payload: dict[str, Any]) -> None:
        await queue.put(sse_frame(event, payload))

    async def drive() -> None:
        renewal = asyncio.create_task(keep_leased(lease, heartbeat_seconds))
        try:
            await run(emit)
        finally:
            with anyio.CancelScope(shield=True):
                renewal.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await renewal
                await queue.put(None)
                await lease.release()

    task = asyncio.create_task(drive())
    RUNNING_TURNS.add(task)
    task.add_done_callback(RUNNING_TURNS.discard)
    while True:
        try:
            frame = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
        except TimeoutError:
            yield HEARTBEAT_FRAME
            continue
        if frame is None:
            break
        yield frame
    await task
