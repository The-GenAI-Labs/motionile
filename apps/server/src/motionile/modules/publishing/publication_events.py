import json
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Final, Protocol, cast
from uuid import UUID

import anyio
import structlog
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.db import after_commit
from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.modules.publishing.ports import PublicationMessage

CHANNEL_NAMESPACE: Final = "publication"
SETTLED_EVENT_TYPES: Final = frozenset({"publication.completed", "publication.partially_failed", "publication.failed"})

logger = structlog.get_logger(__name__)

type Polled = Mapping[str, object] | None


def publication_channel(keys: RedisKeyBuilder, publication_id: UUID) -> str:
    return keys.key(CHANNEL_NAMESPACE, publication_id)


def message_json(message: PublicationMessage) -> str:
    document: dict[str, object] = {
        "type": message.type,
        "publicationId": str(message.publication_id),
        "publicationStatus": message.publication_status,
        "at": message.at.isoformat(),
        "targetId": str(message.target_id) if message.target_id is not None else None,
        "targetStatus": message.target_status,
        "platform": message.platform,
        "detail": message.detail,
    }
    return json.dumps(document, separators=(",", ":"))


def clean_detail(raw: object) -> dict[str, str | int | None]:
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, str | int | None] = {}
    for key, value in cast("dict[object, object]", raw).items():
        if value is None or isinstance(value, str | int):
            cleaned[str(key)] = value
    return cleaned


def parse_message(raw: bytes | str) -> PublicationMessage | None:
    try:
        document = json.loads(raw)
        target = document.get("targetId")
        raw_detail: object = document.get("detail")
        return PublicationMessage(
            type=str(document["type"]),
            publication_id=UUID(str(document["publicationId"])),
            publication_status=str(document["publicationStatus"]),
            at=datetime.fromisoformat(str(document["at"])),
            target_id=UUID(str(target)) if target is not None else None,
            target_status=document.get("targetStatus"),
            platform=document.get("platform"),
            detail=clean_detail(raw_detail),
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


class PubSubLike(Protocol):
    async def subscribe(self, channel: str) -> None: ...

    async def unsubscribe(self, channel: str) -> None: ...

    async def aclose(self) -> None: ...

    async def get_message(self, *, ignore_subscribe_messages: bool, timeout: float) -> Polled: ...  # noqa: ASYNC109


class PublishingClient(Protocol):
    async def publish(self, channel: str, message: str) -> int: ...

    def pubsub(self) -> PubSubLike: ...


class PublicationSubscription:
    def __init__(self, pubsub: PubSubLike) -> None:
        self._pubsub = pubsub

    async def next(self, timeout_seconds: float) -> PublicationMessage | None:
        message = await self._pubsub.get_message(ignore_subscribe_messages=True, timeout=timeout_seconds)
        if message is None:
            return None
        data = message.get("data")
        if not isinstance(data, bytes | str):
            return None
        return parse_message(data)


class PublicationEvents:
    def __init__(self, store: RedisStore) -> None:
        self._store = store

    def _client(self) -> PublishingClient:
        return cast("PublishingClient", self._store.client)

    def channel(self, publication_id: UUID) -> str:
        return publication_channel(self._store.keys, publication_id)

    def emit(self, session: AsyncSession, message: PublicationMessage) -> None:
        async def deliver() -> None:
            await self.publish(message)

        after_commit(session, deliver)

    async def publish(self, message: PublicationMessage) -> None:
        try:
            await self._client().publish(self.channel(message.publication_id), message_json(message))
        except (RedisError, OSError):
            logger.warning("publishing.event_publish_failed", publication_id=str(message.publication_id))

    @asynccontextmanager
    async def subscribe(self, publication_id: UUID) -> AsyncGenerator[PublicationSubscription]:
        pubsub = self._client().pubsub()
        channel = self.channel(publication_id)
        await pubsub.subscribe(channel)
        try:
            yield PublicationSubscription(pubsub)
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await pubsub.unsubscribe(channel)
                    await pubsub.aclose()
                except (RedisError, OSError):
                    logger.warning("publishing.event_unsubscribe_failed", publication_id=str(publication_id))
