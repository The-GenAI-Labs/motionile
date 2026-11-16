from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID

import anyio
import orjson
import pytest
from fakeredis.aioredis import FakeRedis
from mcp.server.context import ServerRequestContext
from mcp.server.subscriptions import SUBSCRIPTION_ID_META_KEY, ResourceUpdated, ServerEvent
from mcp.shared.exceptions import MCPError
from mcp_types import SubscriptionFilter, SubscriptionsListenRequestParams, SubscriptionsListenResult
from tests.fakes.mcp import PUBLICATION_ID, RENDER_ID, VIDEO_ID, principal
from tests.unit.mcp_server.support import new_world, no_pubsub

from motionile.core.clock import FrozenClock
from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.mcp.backend.listen_slots import LISTEN_NAMESPACE, StreamListenSlots
from motionile.mcp.ports import ListenLeaseLostError, ListenLimitReachedError
from motionile.mcp.principal import McpPrincipal
from motionile.mcp.scopes import CATALOG_READ, SCOPES
from motionile.mcp.subscriptions import OwnedListenHandler, RedisSubscriptionBus, ownership, uri_for_channel
from motionile.modules.media import StreamSlots
from motionile.modules.media.stream_slots import KEY_TTL, LEASE_SECONDS

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
USER = UUID("0199eb00-0000-7000-8000-0000000000c1")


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


class LateRender:
    def __init__(self) -> None:
        self.video: UUID | None = None
        self.lookups = 0

    async def video_of_render(self, render_id: UUID) -> UUID | None:
        del render_id
        self.lookups += 1
        return self.video


async def test_a_render_without_a_video_yet_is_looked_up_again_and_known_ones_are_cached() -> None:
    renders = LateRender()
    bus = RedisSubscriptionBus(no_pubsub, "mo", renders, clock=Ticks())
    received: list[ServerEvent] = []
    bus.subscribe(received.append)

    await bus.deliver(f"mo:render:{RENDER_ID}", progress("completed", 100))
    renders.video = VIDEO_ID
    await bus.deliver(f"mo:render:{RENDER_ID}", progress("completed", 100))
    await bus.deliver(f"mo:render:{RENDER_ID}", progress("failed", 100))

    assert received == [ResourceUpdated(uri=VIDEO_URI)] * 2
    assert renders.lookups == 2


class Lease:
    def __init__(self, *, kept: bool = True, max_seconds: float = 60.0) -> None:
        self.renewed = 0
        self.released = False
        self.kept = kept
        self._max_seconds = max_seconds

    @property
    def renew_every_seconds(self) -> float:
        return 0.01

    @property
    def max_seconds(self) -> float:
        return self._max_seconds

    async def renew(self) -> None:
        self.renewed += 1
        if not self.kept:
            raise ListenLeaseLostError

    async def release(self) -> None:
        self.released = True


class Slots:
    def __init__(self, free: int, *, kept: bool = True, max_seconds: float = 60.0) -> None:
        self.free = free
        self.kept = kept
        self.max_seconds = max_seconds
        self.leases: list[Lease] = []

    async def acquire(self, user_id: UUID) -> Lease:
        del user_id
        if self.free == 0:
            raise ListenLimitReachedError
        self.free -= 1
        lease = Lease(kept=self.kept, max_seconds=self.max_seconds)
        self.leases.append(lease)
        return lease


class SlowListen:
    def __init__(self, seconds: float = 0.05) -> None:
        self.seconds = seconds

    async def __call__(
        self, ctx: ServerRequestContext[Any, Any], params: SubscriptionsListenRequestParams
    ) -> SubscriptionsListenResult:
        del ctx, params
        await anyio.sleep(self.seconds)
        return SubscriptionsListenResult()


class OwnershipSpy:
    def __init__(self) -> None:
        self.checked: list[str] = []

    async def __call__(self, principal: McpPrincipal, uri: str) -> bool:
        del principal
        self.checked.append(uri)
        return True


def request_context() -> ServerRequestContext[Any, Any]:
    return cast("ServerRequestContext[Any, Any]", SimpleNamespace(request_id=7))


async def test_each_open_stream_holds_a_renewed_slot_that_is_released_at_the_end() -> None:
    slots = Slots(free=1)
    handler = OwnedListenHandler(
        SlowListen(), lambda _: principal(*SCOPES), ownership(new_world().runtime.backends), slots
    )

    await handler(request_context(), listen_params(VIDEO_URI))

    (lease,) = slots.leases
    assert lease.renewed >= 1
    assert lease.released


async def test_a_user_over_the_stream_limit_is_refused_before_any_ownership_check() -> None:
    inner = CapturingListen()
    owns = OwnershipSpy()
    handler = OwnedListenHandler(inner, lambda _: principal(*SCOPES), owns, Slots(0))

    with pytest.raises(MCPError, match="subscription streams"):
        await handler(request_context(), listen_params(VIDEO_URI))

    assert inner.filters == []
    assert owns.checked == []


async def test_a_listen_without_a_principal_is_refused() -> None:
    inner = CapturingListen()
    handler = OwnedListenHandler(inner, lambda _: None, OwnershipSpy(), Slots(1))

    with pytest.raises(MCPError, match="authenticated"):
        await handler(request_context(), listen_params(VIDEO_URI))

    assert inner.filters == []


async def test_a_stream_whose_slot_was_lost_ends_and_releases_it() -> None:
    slots = Slots(free=1, kept=False)
    handler = OwnedListenHandler(
        SlowListen(seconds=5), lambda _: principal(*SCOPES), ownership(new_world().runtime.backends), slots
    )

    with anyio.fail_after(2), pytest.raises(MCPError, match="lost its slot"):
        await handler(request_context(), listen_params(VIDEO_URI))

    assert slots.leases[0].released


async def test_a_stream_ends_gracefully_once_it_reaches_the_access_token_lifetime() -> None:
    slots = Slots(free=1, max_seconds=0.05)
    handler = OwnedListenHandler(
        SlowListen(seconds=5), lambda _: principal(*SCOPES), ownership(new_world().runtime.backends), slots
    )

    with anyio.fail_after(2):
        result = await handler(request_context(), listen_params(VIDEO_URI))

    assert result.meta == {SUBSCRIPTION_ID_META_KEY: 7}
    assert slots.leases[0].released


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
        await handler(request_context(), listen_params(VIDEO_URI))

    assert slots.leases[0].released


def redis_slots(clock: FrozenClock, limit: int = 3) -> tuple[StreamListenSlots, RedisStore]:
    store = RedisStore(FakeRedis(), RedisKeyBuilder("t"))
    slots = StreamSlots(store, clock, limit=limit, namespace=LISTEN_NAMESPACE)
    return StreamListenSlots(slots, max_seconds=3600.0), store


async def test_renewing_keeps_the_cap_counting_past_the_key_lifetime() -> None:
    clock = FrozenClock(NOW)
    slots, store = redis_slots(clock)
    leases = [await slots.acquire(USER) for _ in range(3)]
    key = store.keys.key(LISTEN_NAMESPACE, USER)
    for minute in range(1, 150):
        clock.set(NOW + timedelta(minutes=minute))
        await store.client.expire(key, 1)
        for lease in leases:
            await lease.renew()

    assert await store.client.ttl(key) > KEY_TTL.total_seconds() - 60
    with pytest.raises(ListenLimitReachedError):
        await slots.acquire(USER)


async def test_renewing_a_pruned_lease_reports_it_lost() -> None:
    clock = FrozenClock(NOW)
    slots, _ = redis_slots(clock, limit=1)
    lease = await slots.acquire(USER)
    clock.set(NOW + timedelta(seconds=LEASE_SECONDS + 1))
    await (await slots.acquire(USER)).release()

    with pytest.raises(ListenLeaseLostError):
        await lease.renew()


async def test_renewing_after_the_key_expired_reports_the_lease_lost() -> None:
    clock = FrozenClock(NOW)
    slots, store = redis_slots(clock)
    lease = await slots.acquire(USER)
    await store.client.delete(store.keys.key(LISTEN_NAMESPACE, USER))

    with pytest.raises(ListenLeaseLostError):
        await lease.renew()
