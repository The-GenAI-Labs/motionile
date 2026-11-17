import json
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from typing import Final, Protocol, cast
from uuid import UUID

import anyio
import structlog
from redis.exceptions import RedisError

from motionile.core.redis import RedisStore

EXPORT_NAMESPACE: Final = "studio.export"
ASSETS_NAMESPACE: Final = "studio.assets"

logger = structlog.get_logger(__name__)

type Polled = Mapping[str, object] | None


class PubSubLike(Protocol):
    async def subscribe(self, channel: str) -> None: ...

    async def unsubscribe(self, channel: str) -> None: ...

    async def aclose(self) -> None: ...

    async def get_message(self, *, ignore_subscribe_messages: bool, timeout: float) -> Polled: ...  # noqa: ASYNC109


class PublishingClient(Protocol):
    async def publish(self, channel: str, message: str) -> int: ...

    def pubsub(self) -> PubSubLike: ...


class Subscription:
    def __init__(self, pubsub: PubSubLike) -> None:
        self._pubsub = pubsub

    async def next(self, timeout_seconds: float) -> dict[str, object] | None:
        message = await self._pubsub.get_message(ignore_subscribe_messages=True, timeout=timeout_seconds)
        if message is None:
            return None
        data = message.get("data")
        if not isinstance(data, bytes | str):
            return None
        try:
            value: object = json.loads(data)
        except json.JSONDecodeError:
            return None
        return cast("dict[str, object]", value) if isinstance(value, dict) else None


class StudioEvents:
    def __init__(self, store: RedisStore) -> None:
        self._store = store

    def _client(self) -> PublishingClient:
        return cast("PublishingClient", self._store.client)

    def export_channel(self, export_id: UUID) -> str:
        return self._store.keys.key(EXPORT_NAMESPACE, export_id)

    def assets_channel(self, project_id: UUID) -> str:
        return self._store.keys.key(ASSETS_NAMESPACE, project_id)

    async def export_changed(self, export_id: UUID, status: str, progress: int, error_code: str | None) -> None:
        payload: dict[str, object] = {"exportId": str(export_id), "status": status, "progress": progress}
        if error_code is not None:
            payload["errorCode"] = error_code
        await self._publish(self.export_channel(export_id), payload)

    async def asset_changed(self, project_id: UUID, asset_id: UUID, status: str) -> None:
        await self._publish(self.assets_channel(project_id), {"assetId": str(asset_id), "status": status})

    async def _publish(self, channel: str, payload: dict[str, object]) -> None:
        try:
            await self._client().publish(channel, json.dumps(payload, separators=(",", ":")))
        except (RedisError, OSError):
            logger.warning("studio.event_publish_failed")

    @asynccontextmanager
    async def subscribe(self, channel: str) -> AsyncGenerator[Subscription]:
        pubsub = self._client().pubsub()
        await pubsub.subscribe(channel)
        try:
            yield Subscription(pubsub)
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await pubsub.unsubscribe(channel)
                    await pubsub.aclose()
                except (RedisError, OSError):
                    logger.warning("studio.event_unsubscribe_failed")
