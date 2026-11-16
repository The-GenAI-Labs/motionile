from typing import Any, cast
from uuid import UUID

import anyio
import orjson
import pytest
from mcp.server.context import ServerRequestContext
from mcp.server.subscriptions import ResourceUpdated, ServerEvent
from mcp.shared.exceptions import MCPError
from mcp_types import SubscriptionFilter, SubscriptionsListenRequestParams, SubscriptionsListenResult
from tests.fakes.mcp import PUBLICATION_ID, RENDER_ID, VIDEO_ID, principal
from tests.unit.mcp_server.support import new_world, no_pubsub

from motionile.mcp.ports import ListenLimitReachedError
from motionile.mcp.principal import McpPrincipal
from motionile.mcp.scopes import CATALOG_READ, SCOPES
from motionile.mcp.subscriptions import OwnedListenHandler, RedisSubscriptionBus, ownership, uri_for_channel


def test_redis_channels_map_to_resource_uris() -> None:
    assert uri_for_channel("mo", f"mo:job:{VIDEO_ID}") == f"motionile://videos/{VIDEO_ID}"
    assert uri_for_channel("mo", f"mo:publication:{PUBLICATION_ID}") == f"motionile://publications/{PUBLICATION_ID}"
    assert uri_for_channel("mo", f"mo:render:{VIDEO_ID}") is None
    assert uri_for_channel("mo", f"other:job:{VIDEO_ID}") is None
    assert uri_for_channel("mo", "mo:job:not-a-uuid") is None


async def test_the_bus_fans_a_redis_message_out_to_local_listeners() -> None:
    bus = RedisSubscriptionBus(no_pubsub, "mo")
    received: list[ServerEvent] = []
    unsubscribe = bus.subscribe(received.append)

    await bus.deliver(f"mo:job:{VIDEO_ID}")
    unsubscribe()
    await bus.deliver(f"mo:job:{VIDEO_ID}")

    assert received == [ResourceUpdated(uri=f"motionile://videos/{VIDEO_ID}")]


class CapturingListen:
    def __init__(self) -> None:
        self.filters: list[SubscriptionFilter] = []

    async def __call__(
        self, ctx: ServerRequestContext[Any, Any], params: SubscriptionsListenRequestParams
    ) -> SubscriptionsListenResult:
        del ctx
        self.filters.append(params.notifications)
        return SubscriptionsListenResult()


def listen_params(*uris: str) -> SubscriptionsListenRequestParams:
    return SubscriptionsListenRequestParams(
        notifications=SubscriptionFilter(resource_subscriptions=list(uris), tools_list_changed=True)
    )


async def owned_filter(who: McpPrincipal, *uris: str) -> SubscriptionFilter:
    inner = CapturingListen()
    handler = OwnedListenHandler(inner, lambda _: who, ownership(new_world().runtime.backends))
    await handler(cast("ServerRequestContext[Any, Any]", object()), listen_params(*uris))
    return inner.filters[0]


async def test_a_listener_only_watches_its_own_videos_and_publications() -> None:
    mine_video = f"motionile://videos/{VIDEO_ID}"
    mine_publication = f"motionile://publications/{PUBLICATION_ID}"
    foreign = f"motionile://videos/{UUID(int=9)}"

    honoured = await owned_filter(principal(*SCOPES), mine_video, foreign, mine_publication, "motionile://styles")

    assert honoured.resource_subscriptions == [mine_video, mine_publication]
    assert honoured.tools_list_changed is None


async def test_a_listener_without_the_scope_watches_nothing() -> None:
    honoured = await owned_filter(principal(CATALOG_READ), f"motionile://videos/{VIDEO_ID}")

    assert honoured.resource_subscriptions is None


VIDEO_URI = f"motionile://videos/{VIDEO_ID}"


class Ticks:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def render_bus(ticks: Ticks) -> RedisSubscriptionBus:
    return RedisSubscriptionBus(no_pubsub, "mo", new_world().runtime.backends.videos, clock=ticks)


def progress(status: str, value: int) -> bytes:
    return orjson.dumps({"renderId": str(RENDER_ID), "status": status, "progress": value})


async def test_render_progress_reaches_the_video_resource_and_is_coalesced() -> None:
    ticks = Ticks()
    bus = render_bus(ticks)
    received: list[ServerEvent] = []
    bus.subscribe(received.append)

    await bus.deliver(f"mo:render:{RENDER_ID}", progress("capturing", 10))
    await bus.deliver(f"mo:render:{RENDER_ID}", progress("capturing", 11))
    await bus.deliver(f"mo:job:{VIDEO_ID}", orjson.dumps({"type": "render.progress", "payload": {}}))
    ticks.now += 2.5
    await bus.deliver(f"mo:render:{RENDER_ID}", progress("encoding", 60))
    await bus.deliver(f"mo:render:{RENDER_ID}", progress("completed", 100))

    assert received == [ResourceUpdated(uri=VIDEO_URI)] * 3


async def test_job_events_other_than_progress_are_never_coalesced() -> None:
    bus = render_bus(Ticks())
    received: list[ServerEvent] = []
    bus.subscribe(received.append)

    await bus.deliver(f"mo:job:{VIDEO_ID}", orjson.dumps({"type": "render.progress"}))
    await bus.deliver(f"mo:job:{VIDEO_ID}", orjson.dumps({"type": "job.completed"}))

    assert received == [ResourceUpdated(uri=VIDEO_URI)] * 2


async def test_renders_of_no_video_and_unwatched_buses_publish_nothing() -> None:
    bus = render_bus(Ticks())
    await bus.deliver(f"mo:render:{RENDER_ID}", progress("capturing", 10))
    received: list[ServerEvent] = []
    bus.subscribe(received.append)

    await bus.deliver(f"mo:render:{UUID(int=77)}", progress("capturing", 10))

    assert received == []


class Lease:
    def __init__(self) -> None:
        self.renewed = 0
        self.released = False

    @property
    def renew_every_seconds(self) -> float:
        return 0.01

    async def renew(self) -> None:
        self.renewed += 1

    async def release(self) -> None:
        self.released = True


class Slots:
    def __init__(self, free: int) -> None:
        self.free = free
        self.leases: list[Lease] = []

    async def acquire(self, user_id: UUID) -> Lease:
        del user_id
        if self.free == 0:
            raise ListenLimitReachedError
        self.free -= 1
        lease = Lease()
        self.leases.append(lease)
        return lease


class SlowListen:
    async def __call__(
        self, ctx: ServerRequestContext[Any, Any], params: SubscriptionsListenRequestParams
    ) -> SubscriptionsListenResult:
        del ctx, params
        await anyio.sleep(0.05)
        return SubscriptionsListenResult()


async def test_each_open_stream_holds_a_renewed_slot_that_is_released_at_the_end() -> None:
    slots = Slots(free=1)
    handler = OwnedListenHandler(
        SlowListen(), lambda _: principal(*SCOPES), ownership(new_world().runtime.backends), slots
    )

    await handler(cast("ServerRequestContext[Any, Any]", object()), listen_params(VIDEO_URI))

    (lease,) = slots.leases
    assert lease.renewed >= 1
    assert lease.released


async def test_a_user_over_the_stream_limit_is_refused_before_anything_is_streamed() -> None:
    inner = CapturingListen()
    handler = OwnedListenHandler(inner, lambda _: principal(*SCOPES), ownership(new_world().runtime.backends), Slots(0))

    with pytest.raises(MCPError, match="subscription streams"):
        await handler(cast("ServerRequestContext[Any, Any]", object()), listen_params(VIDEO_URI))

    assert inner.filters == []


async def test_a_failing_stream_still_releases_its_slot_with_the_original_error() -> None:
    class Failing:
        async def __call__(
            self, ctx: ServerRequestContext[Any, Any], params: SubscriptionsListenRequestParams
        ) -> SubscriptionsListenResult:
            del ctx, params
            raise MCPError(-32603, "broken stream")

    slots = Slots(free=1)
    handler = OwnedListenHandler(
        Failing(), lambda _: principal(*SCOPES), ownership(new_world().runtime.backends), slots
    )

    with pytest.raises(MCPError, match="broken stream"):
        await handler(cast("ServerRequestContext[Any, Any]", object()), listen_params(VIDEO_URI))

    assert slots.leases[0].released
