from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Final, Protocol
from uuid import UUID

import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

from motionile.core.redis import RedisStore
from motionile.modules.brand.schemas import BrandPreviewAspect, BrandPreviewStatus

PREVIEW_NAMESPACE: Final = "brand.preview"
PENDING_NAMESPACE: Final = "brand.preview_pending"

logger = structlog.get_logger(__name__)


class PreviewModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        extra="forbid",
        frozen=True,
    )


class StoredStill(PreviewModel):
    scene_id: str
    aspect: BrandPreviewAspect
    key: str
    width: int = Field(ge=1)
    height: int = Field(ge=1)


class PreviewState(PreviewModel):
    preview_id: UUID
    status: BrandPreviewStatus
    scene_ids: tuple[str, ...]
    stills: tuple[StoredStill, ...] = ()
    error_code: str | None = None
    requested_at: datetime
    finished_at: datetime | None = None

    def finished(self, at: datetime, stills: Sequence[StoredStill]) -> "PreviewState":
        return self.model_copy(update={"status": "ready", "stills": tuple(stills), "finished_at": at})

    def failed(self, at: datetime, code: str) -> "PreviewState":
        return self.model_copy(update={"status": "failed", "error_code": code, "finished_at": at})


class PendingPreview(PreviewModel):
    profile_id: UUID
    preview_id: UUID


class PreviewStates(Protocol):
    async def load(self, user_id: UUID, profile_id: UUID) -> PreviewState | None: ...

    async def save(self, user_id: UUID, profile_id: UUID, state: PreviewState, ttl: timedelta) -> None: ...

    async def delete(self, user_id: UUID, profile_id: UUID) -> None: ...

    async def claim(self, user_id: UUID, pending: PendingPreview, ttl: timedelta) -> bool: ...

    async def release(self, user_id: UUID, preview_id: UUID) -> None: ...


class PreviewStateEraser(Protocol):
    async def delete(self, user_id: UUID, profile_id: UUID) -> None: ...


def pending_of(raw: bytes | None) -> PendingPreview | None:
    if raw is None:
        return None
    try:
        return PendingPreview.model_validate_json(raw)
    except ValidationError:
        return None


class RedisPreviewStates:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    def _key(self, user_id: UUID, profile_id: UUID) -> str:
        return self._redis.keys.key(PREVIEW_NAMESPACE, str(user_id), str(profile_id))

    def _pending_key(self, user_id: UUID) -> str:
        return self._redis.keys.key(PENDING_NAMESPACE, str(user_id))

    async def load(self, user_id: UUID, profile_id: UUID) -> PreviewState | None:
        raw = await self._redis.get(self._key(user_id, profile_id))
        if raw is None:
            return None
        try:
            return PreviewState.model_validate_json(raw)
        except ValidationError:
            logger.warning("brand.preview_state_unreadable", profile_id=str(profile_id))
            return None

    async def save(self, user_id: UUID, profile_id: UUID, state: PreviewState, ttl: timedelta) -> None:
        await self._redis.set(self._key(user_id, profile_id), state.model_dump_json(by_alias=True), ttl=ttl)

    async def delete(self, user_id: UUID, profile_id: UUID) -> None:
        await self._redis.delete(self._key(user_id, profile_id))
        key = self._pending_key(user_id)
        raw = await self._redis.get(key)
        holder = pending_of(raw)
        if raw is not None and (holder is None or holder.profile_id == profile_id):
            await self._redis.delete_if_equal(key, raw)

    async def claim(self, user_id: UUID, pending: PendingPreview, ttl: timedelta) -> bool:
        key = self._pending_key(user_id)
        value = pending.model_dump_json(by_alias=True)
        if await self._redis.set_if_absent(key, value, ttl=ttl):
            return True
        raw = await self._redis.get(key)
        holder = pending_of(raw)
        if holder is not None:
            return holder == pending
        if raw is not None:
            await self._redis.delete_if_equal(key, raw)
        return await self._redis.set_if_absent(key, value, ttl=ttl)

    async def release(self, user_id: UUID, preview_id: UUID) -> None:
        key = self._pending_key(user_id)
        raw = await self._redis.get(key)
        holder = pending_of(raw)
        if raw is not None and holder is not None and holder.preview_id == preview_id:
            await self._redis.delete_if_equal(key, raw)

    async def forget_pending(self, user_id: UUID) -> None:
        await self._redis.delete(self._pending_key(user_id))
