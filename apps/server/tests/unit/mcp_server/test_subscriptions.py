from typing import Any, cast
from uuid import UUID

from mcp.server.context import ServerRequestContext
from mcp.server.subscriptions import ResourceUpdated, ServerEvent
from mcp_types import SubscriptionFilter, SubscriptionsListenRequestParams, SubscriptionsListenResult
from tests.fakes.mcp import PUBLICATION_ID, VIDEO_ID, principal
from tests.unit.mcp_server.support import new_world, no_pubsub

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
