import time
from collections import OrderedDict
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, Final, Protocol, cast
from uuid import UUID

import anyio
import orjson
import structlog
from mcp.server.context import ServerRequestContext
from mcp.server.subscriptions import (
    SUBSCRIPTION_ID_META_KEY,
    InMemorySubscriptionBus,
    ResourceUpdated,
    ServerEvent,
)
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_REQUEST, SubscriptionsListenRequestParams, SubscriptionsListenResult

from motionile.mcp.links import PUBLICATION_URI_PREFIX, VIDEO_URI_PREFIX
from motionile.mcp.ports import Backends, ListenLease, ListenLeaseLostError, ListenLimitReachedError, ListenSlots
from motionile.mcp.principal import McpPrincipal
from motionile.mcp.scopes import PUBLISHING_READ, VIDEOS_READ

MAX_SUBSCRIPTIONS_PER_STREAM: Final = 50
RECONNECT_SECONDS: Final = 2.0
POLL_TIMEOUT_SECONDS: Final = 1.0
PROGRESS_INTERVAL_SECONDS: Final = 2.0
MAX_TRACKED_URIS: Final = 4096
MAX_CACHED_RENDERS: Final = 2048
JOB_NAMESPACE: Final = "job"
PUBLICATION_NAMESPACE: Final = "publication"
RENDER_NAMESPACE: Final = "render"
CHANNEL_URIS: Final = {JOB_NAMESPACE: VIDEO_URI_PREFIX, PUBLICATION_NAMESPACE: PUBLICATION_URI_PREFIX}
WATCHED_NAMESPACES: Final = (JOB_NAMESPACE, PUBLICATION_NAMESPACE, RENDER_NAMESPACE)
RENDER_PROGRESS_EVENT: Final = "render.progress"
TERMINAL_RENDER_STATUSES: Final = frozenset({"completed", "failed", "cancelled"})
LISTEN_LIMIT_MESSAGE: Final = (
    "This account already has the most subscription streams open. Close one, or poll get_video instead."
)
LISTEN_LOST_MESSAGE: Final = "This subscription stream lost its slot. Open a new stream to keep listening."
LISTEN_UNAUTHENTICATED_MESSAGE: Final = "Subscription streams need an authenticated connection."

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


class RenderVideos(Protocol):
    async def video_of_render(self, render_id: UUID) -> UUID | None: ...


def channel_target(prefix: str, channel: str) -> tuple[str, UUID] | None:
    parts = channel.split(":")
    if len(parts) != len(("prefix", "namespace", "id")) or parts[0] != prefix:
        return None
    if parts[1] not in WATCHED_NAMESPACES:
        return None
    try:
        return parts[1], UUID(parts[2])
    except ValueError:
        return None


def uri_for_channel(prefix: str, channel: str) -> str | None:
    target = channel_target(prefix, channel)
    if target is None or target[0] not in CHANNEL_URIS:
        return None
    return f"{CHANNEL_URIS[target[0]]}{target[1]}"


def message_fields(data: object) -> dict[str, object]:
    if not isinstance(data, bytes | str):
        return {}
    try:
        decoded: object = orjson.loads(data)
    except orjson.JSONDecodeError:
        return {}
    return cast("dict[str, object]", decoded) if isinstance(decoded, dict) else {}


def is_progress(namespace: str, data: object) -> bool:
    fields = message_fields(data)
    if namespace == RENDER_NAMESPACE:
        return fields.get("status") not in TERMINAL_RENDER_STATUSES
    return namespace == JOB_NAMESPACE and fields.get("type") == RENDER_PROGRESS_EVENT


class RedisSubscriptionBus:
    def __init__(
        self,
        pubsub_factory: Callable[[], PubSub],
        key_prefix: str,
        renders: RenderVideos | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        progress_interval: float = PROGRESS_INTERVAL_SECONDS,
    ) -> None:
        self._local = InMemorySubscriptionBus()
        self._pubsub_factory = pubsub_factory
        self._prefix = key_prefix
        self._renders = renders
        self._clock = clock
        self._progress_interval = progress_interval
        self._listeners = 0
        self._delivered: OrderedDict[str, float] = OrderedDict()
        self._videos: OrderedDict[UUID, UUID] = OrderedDict()

    async def publish(self, event: ServerEvent) -> None:
        await self._local.publish(event)

    def subscribe(self, listener: Callable[[ServerEvent], None]) -> Callable[[], None]:
        unsubscribe = self._local.subscribe(listener)
        self._listeners += 1
        active = True

        def release() -> None:
            nonlocal active
            if active:
                active = False
                self._listeners -= 1
            unsubscribe()

        return release

    async def deliver(self, channel: str, data: object = None) -> None:
        target = channel_target(self._prefix, channel)
        if target is None or self._listeners == 0:
            return
        namespace, identifier = target
        uri = await self._uri_of(namespace, identifier)
        if uri is None or (is_progress(namespace, data) and self._recently_delivered(uri)):
            return
        self._remember(uri)
        await self._local.publish(ResourceUpdated(uri=uri))

    async def _uri_of(self, namespace: str, identifier: UUID) -> str | None:
        if namespace != RENDER_NAMESPACE:
            return f"{CHANNEL_URIS[namespace]}{identifier}"
        video = await self._video_of(identifier)
        return f"{VIDEO_URI_PREFIX}{video}" if video is not None else None

    async def _video_of(self, render_id: UUID) -> UUID | None:
        if render_id in self._videos:
            self._videos.move_to_end(render_id)
            return self._videos[render_id]
        if self._renders is None:
            return None
        try:
            video = await self._renders.video_of_render(render_id)
        except (OSError, ConnectionError, TimeoutError) as error:
            logger.warning("mcp.subscriptions_render_lookup_failed", error=type(error).__name__)
            return None
        if video is not None:
            self._videos[render_id] = video
            while len(self._videos) > MAX_CACHED_RENDERS:
                self._videos.popitem(last=False)
        return video

    def _recently_delivered(self, uri: str) -> bool:
        last = self._delivered.get(uri)
        return last is not None and self._clock() - last < self._progress_interval

    def _remember(self, uri: str) -> None:
        self._delivered[uri] = self._clock()
        self._delivered.move_to_end(uri)
        while len(self._delivered) > MAX_TRACKED_URIS:
            self._delivered.popitem(last=False)

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None]:
        async with anyio.create_task_group() as group:
            group.start_soon(self._pump)
            try:
                yield
            finally:
                group.cancel_scope.cancel()

    async def _pump(self) -> None:
        patterns = [f"{self._prefix}:{namespace}:*" for namespace in WATCHED_NAMESPACES]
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
                        await self.deliver(name, fields.get("data"))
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


def single_error(group: BaseExceptionGroup[BaseException]) -> BaseException:
    leaves: list[BaseException] = []
    pending: list[BaseException] = list(group.exceptions)
    while pending:
        current = pending.pop()
        if isinstance(current, BaseExceptionGroup):
            pending.extend(cast("BaseExceptionGroup[BaseException]", current).exceptions)
        else:
            leaves.append(current)
    return leaves[0] if len(leaves) == 1 else group


class OwnedListenHandler:
    def __init__(
        self, inner: ListenCall, principal_of: PrincipalOf, owns: Ownership, slots: ListenSlots | None = None
    ) -> None:
        self._inner = inner
        self._principal_of = principal_of
        self._owns = owns
        self._slots = slots

    async def __call__(
        self, ctx: ServerRequestContext[Any, Any], params: SubscriptionsListenRequestParams
    ) -> SubscriptionsListenResult:
        principal = self._principal_of(ctx)
        if principal is None:
            raise MCPError(INVALID_REQUEST, LISTEN_UNAUTHENTICATED_MESSAGE)
        if self._slots is None:
            return await self._inner(ctx, await self._filtered(principal, params))
        try:
            lease = await self._slots.acquire(principal.user_id)
        except ListenLimitReachedError:
            raise MCPError(INVALID_REQUEST, LISTEN_LIMIT_MESSAGE) from None
        try:
            filtered = await self._filtered(principal, params)
            with anyio.move_on_after(lease.max_seconds):
                async with self._renewing(lease):
                    return await self._inner(ctx, filtered)
            return SubscriptionsListenResult(_meta={SUBSCRIPTION_ID_META_KEY: ctx.request_id})
        finally:
            await lease.release()

    @asynccontextmanager
    async def _renewing(self, lease: ListenLease) -> AsyncGenerator[None]:
        try:
            async with anyio.create_task_group() as group:
                group.start_soon(self._keep, lease)
                try:
                    yield
                finally:
                    group.cancel_scope.cancel()
        except BaseExceptionGroup as failure:
            error = single_error(failure)
            if isinstance(error, ListenLeaseLostError):
                raise MCPError(INVALID_REQUEST, LISTEN_LOST_MESSAGE) from None
            raise error from None

    @staticmethod
    async def _keep(lease: ListenLease) -> None:
        while True:
            await anyio.sleep(lease.renew_every_seconds)
            await lease.renew()

    async def _filtered(
        self, principal: McpPrincipal, params: SubscriptionsListenRequestParams
    ) -> SubscriptionsListenRequestParams:
        requested = params.notifications.resource_subscriptions or []
        allowed: list[str] = []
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
        return params.model_copy(update={"notifications": notifications})
