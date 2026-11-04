from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, Final, Protocol, cast
from uuid import UUID

import anyio
import structlog
from mcp.server.context import ServerRequestContext
from mcp.server.subscriptions import InMemorySubscriptionBus, ResourceUpdated, ServerEvent
from mcp_types import SubscriptionsListenRequestParams, SubscriptionsListenResult

from motionile.mcp.links import PUBLICATION_URI_PREFIX, VIDEO_URI_PREFIX
from motionile.mcp.ports import Backends
from motionile.mcp.principal import McpPrincipal
from motionile.mcp.scopes import PUBLISHING_READ, VIDEOS_READ

MAX_SUBSCRIPTIONS_PER_STREAM: Final = 50
RECONNECT_SECONDS: Final = 2.0
POLL_TIMEOUT_SECONDS: Final = 1.0
CHANNEL_URIS: Final = {"job": VIDEO_URI_PREFIX, "publication": PUBLICATION_URI_PREFIX}

logger = structlog.get_logger(__name__)


class PubSubClient(Protocol):
    def pubsub(self) -> "PubSub": ...


class PubSub(Protocol):
    async def psubscribe(self, *patterns: str) -> None: ...

    async def get_message(
        self,
        ignore_subscribe_messages: bool = False,
        timeout: float | None = 0.0,  # noqa: ASYNC109
    ) -> Any: ...

    async def aclose(self) -> None: ...


def uri_for_channel(prefix: str, channel: str) -> str | None:
    parts = channel.split(":")
    if len(parts) != len(("prefix", "namespace", "id")) or parts[0] != prefix:
        return None
    base = CHANNEL_URIS.get(parts[1])
    if base is None:
        return None
    try:
        return f"{base}{UUID(parts[2])}"
    except ValueError:
        return None


class RedisSubscriptionBus:
    def __init__(self, pubsub_factory: Callable[[], PubSub], key_prefix: str) -> None:
        self._local = InMemorySubscriptionBus()
        self._pubsub_factory = pubsub_factory
        self._prefix = key_prefix

    async def publish(self, event: ServerEvent) -> None:
        await self._local.publish(event)

    def subscribe(self, listener: Callable[[ServerEvent], None]) -> Callable[[], None]:
        return self._local.subscribe(listener)

    async def deliver(self, channel: str) -> None:
        uri = uri_for_channel(self._prefix, channel)
        if uri is not None:
            await self._local.publish(ResourceUpdated(uri=uri))

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None]:
        async with anyio.create_task_group() as group:
            group.start_soon(self._pump)
            try:
                yield
            finally:
                group.cancel_scope.cancel()

    async def _pump(self) -> None:
        patterns = [f"{self._prefix}:{namespace}:*" for namespace in CHANNEL_URIS]
        while True:
            pubsub = self._pubsub_factory()
            try:
                await pubsub.psubscribe(*patterns)
                while True:
                    message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=POLL_TIMEOUT_SECONDS)
                    if not isinstance(message, dict):
                        continue
                    fields = cast("dict[str, object]", message)
                    if fields.get("type") == "pmessage":
                        channel = fields.get("channel")
                        name = channel.decode() if isinstance(channel, bytes) else str(channel)
                        await self.deliver(name)
            except (OSError, ConnectionError, TimeoutError) as error:
                logger.warning("mcp.subscriptions_disconnected", error=type(error).__name__)
            finally:
                await pubsub.aclose()
            await anyio.sleep(RECONNECT_SECONDS)


type PrincipalOf = Callable[[ServerRequestContext[Any, Any]], McpPrincipal | None]
type ListenCall = Callable[
    [ServerRequestContext[Any, Any], SubscriptionsListenRequestParams], Awaitable[SubscriptionsListenResult]
]
type Ownership = Callable[[McpPrincipal, str], Awaitable[bool]]


def ownership(backends: Backends) -> Ownership:
    async def owns(principal: McpPrincipal, uri: str) -> bool:
        for prefix, scope, check in (
            (VIDEO_URI_PREFIX, VIDEOS_READ, backends.videos.owns),
            (PUBLICATION_URI_PREFIX, PUBLISHING_READ, backends.publishing.owns),
        ):
            if uri.startswith(prefix) and scope in principal.scopes:
                try:
                    return await check(principal.user_id, UUID(uri.removeprefix(prefix)))
                except ValueError:
                    return False
        return False

    return owns


class OwnedListenHandler:
    def __init__(self, inner: ListenCall, principal_of: PrincipalOf, owns: Ownership) -> None:
        self._inner = inner
        self._principal_of = principal_of
        self._owns = owns

    async def __call__(
        self, ctx: ServerRequestContext[Any, Any], params: SubscriptionsListenRequestParams
    ) -> SubscriptionsListenResult:
        principal = self._principal_of(ctx)
        requested = params.notifications.resource_subscriptions or []
        allowed: list[str] = []
        if principal is not None:
            for uri in requested[:MAX_SUBSCRIPTIONS_PER_STREAM]:
                if await self._owns(principal, uri):
                    allowed.append(uri)
        notifications = params.notifications.model_copy(
            update={
                "resource_subscriptions": allowed or None,
                "tools_list_changed": None,
                "prompts_list_changed": None,
                "resources_list_changed": None,
            }
        )
        return await self._inner(ctx, params.model_copy(update={"notifications": notifications}))
