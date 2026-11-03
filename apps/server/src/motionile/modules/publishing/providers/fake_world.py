from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter
from pydantic.alias_generators import to_camel

from motionile.core.redis import RedisStore
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.providers.base import (
    AccountIdentity,
    PostState,
    ProviderLimits,
    StatusResult,
)
from motionile.modules.publishing.providers.errors import ProviderCallError, Stage

FAILURES_NAMESPACE: Final = "publishing.fake_failures"
STATUS_NAMESPACE: Final = "publishing.fake_status"
LIMITS_NAMESPACE: Final = "publishing.fake_limits"
IDENTITIES_NAMESPACE: Final = "publishing.fake_identities"
CALLS_NAMESPACE: Final = "publishing.fake_calls"
ANY_ACCOUNT: Final = "any"
WORLD_TTL: Final = timedelta(hours=6)
TTL_MILLISECONDS: Final = int(WORLD_TTL.total_seconds() * 1_000)
MAX_RECORDED_CALLS: Final = 2_000
SERVICE_UNAVAILABLE: Final = 503
UNAUTHORIZED: Final = 401
TOO_MANY_REQUESTS: Final = 429
UNPROCESSABLE: Final = 422
FORBIDDEN: Final = 403


class ScriptModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid", frozen=True)


class FailureKind(StrEnum):
    TRANSIENT = "transient"
    AUTH = "auth"
    RATE_LIMITED = "rate_limited"
    VALIDATION = "validation"
    REJECTED = "rejected"
    TIMEOUT = "timeout"


FAILURE_STATUSES: Final = {
    FailureKind.TRANSIENT: SERVICE_UNAVAILABLE,
    FailureKind.AUTH: UNAUTHORIZED,
    FailureKind.RATE_LIMITED: TOO_MANY_REQUESTS,
    FailureKind.VALIDATION: UNPROCESSABLE,
    FailureKind.REJECTED: FORBIDDEN,
}


class FailureScript(ScriptModel):
    kind: FailureKind
    retry_after_seconds: int | None = Field(default=None, ge=1, le=86_400)
    message: str | None = Field(default=None, min_length=1, max_length=200)

    def error(self) -> ProviderCallError:
        message = self.message or f"The scripted platform failed with {self.kind.value}."
        if self.kind is FailureKind.TIMEOUT:
            return ProviderCallError(message, transport=True)
        retry_after = timedelta(seconds=self.retry_after_seconds) if self.retry_after_seconds is not None else None
        return ProviderCallError(message, status_code=FAILURE_STATUSES[self.kind], retry_after=retry_after)


class StatusScript(ScriptModel):
    state: PostState
    external_post_id: str | None = Field(default=None, min_length=1, max_length=200)
    external_url: str | None = Field(default=None, min_length=1, max_length=2_048)
    detail: str | None = Field(default=None, min_length=1, max_length=200)

    def result(self) -> StatusResult:
        return StatusResult(self.state, self.external_post_id, self.external_url, self.detail)


class LimitsScript(ScriptModel):
    max_duration_ms: int | None = Field(default=None, ge=1)
    max_size_bytes: int | None = Field(default=None, ge=1)
    remaining_posts: int | None = Field(default=None, ge=0)
    privacy_options: list[str] = Field(default_factory=list[str], max_length=10)
    details: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue], max_length=20)

    def limits(self) -> ProviderLimits:
        return ProviderLimits(
            max_duration_ms=self.max_duration_ms,
            max_size_bytes=self.max_size_bytes,
            remaining_posts=self.remaining_posts,
            privacy_options=tuple(self.privacy_options),
            details=self.details,
        )


class IdentityScript(ScriptModel):
    external_id: str = Field(min_length=1, max_length=200)
    handle: str | None = Field(default=None, min_length=1, max_length=100)
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    account_type: str | None = Field(default=None, min_length=1, max_length=40)
    avatar_url: str | None = Field(default=None, min_length=1, max_length=2_048)

    def identity(self) -> AccountIdentity:
        return AccountIdentity(
            external_id=self.external_id,
            handle=self.handle,
            display_name=self.display_name,
            account_type=self.account_type,
            avatar_url=self.avatar_url,
        )


class CallRecord(ScriptModel):
    stage: Stage
    platform: Platform
    account_id: UUID | None = None
    at: datetime
    failed: bool = False
    target_id: UUID | None = None
    title: str | None = None
    caption: str | None = None
    hashtags: list[str] = Field(default_factory=list[str])
    settings: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    embed_url: str | None = None
    canonical_url: str | None = None
    has_article: bool = False
    article_text: str | None = None
    has_thumbnail: bool = False
    has_subtitles: bool = False
    video_width: int | None = None
    video_height: int | None = None
    video_pulled_by_url: bool = False
    bytes_sent: int | None = None


FAILURE = TypeAdapter(FailureScript)
STATUS = TypeAdapter(StatusScript)
LIMITS = TypeAdapter(LimitsScript)
IDENTITIES = TypeAdapter(list[IdentityScript])
CALL = TypeAdapter(CallRecord)


def scope_of(account_id: UUID | None) -> str:
    return ANY_ACCOUNT if account_id is None else str(account_id)


def scopes_for_lookup(account_id: UUID | None) -> tuple[str, ...]:
    if account_id is None:
        return (ANY_ACCOUNT,)
    return (str(account_id), ANY_ACCOUNT)


class FakeWorld:
    def __init__(self, store: RedisStore) -> None:
        self._store = store

    def _key(self, namespace: str, platform: Platform, *parts: str) -> str:
        return self._store.keys.key(namespace, platform.value, *parts)

    async def push_failures(
        self, platform: Platform, account_id: UUID | None, stage: Stage, failure: FailureScript, count: int
    ) -> None:
        key = self._key(FAILURES_NAMESPACE, platform, scope_of(account_id), stage.value)
        payload = FAILURE.dump_json(failure)
        async with self._store.client.pipeline(transaction=True) as pipeline:
            for _ in range(count):
                pipeline.rpush(key, payload)
            pipeline.pexpire(key, TTL_MILLISECONDS)
            await pipeline.execute()

    async def take_failure(self, platform: Platform, account_id: UUID | None, stage: Stage) -> FailureScript | None:
        for scope in scopes_for_lookup(account_id):
            popped = await self._store.client.lpop(self._key(FAILURES_NAMESPACE, platform, scope, stage.value))
            if isinstance(popped, bytes | str):
                return FAILURE.validate_json(popped)
        return None

    async def pending_failures(self, platform: Platform, account_id: UUID | None, stage: Stage) -> int:
        key = self._key(FAILURES_NAMESPACE, platform, scope_of(account_id), stage.value)
        return int(await self._store.client.llen(key))

    async def put_status(self, platform: Platform, account_id: UUID | None, script: StatusScript) -> None:
        await self._store.set(
            self._key(STATUS_NAMESPACE, platform, scope_of(account_id)), STATUS.dump_json(script), ttl=WORLD_TTL
        )

    async def status_for(self, platform: Platform, account_id: UUID | None) -> StatusScript | None:
        for scope in scopes_for_lookup(account_id):
            raw = await self._store.get(self._key(STATUS_NAMESPACE, platform, scope))
            if raw is not None:
                return STATUS.validate_json(raw)
        return None

    async def put_limits(self, platform: Platform, account_id: UUID | None, script: LimitsScript) -> None:
        await self._store.set(
            self._key(LIMITS_NAMESPACE, platform, scope_of(account_id)), LIMITS.dump_json(script), ttl=WORLD_TTL
        )

    async def limits_for(self, platform: Platform, account_id: UUID | None) -> LimitsScript | None:
        for scope in scopes_for_lookup(account_id):
            raw = await self._store.get(self._key(LIMITS_NAMESPACE, platform, scope))
            if raw is not None:
                return LIMITS.validate_json(raw)
        return None

    async def put_identities(self, platform: Platform, identities: list[IdentityScript]) -> None:
        await self._store.set(
            self._key(IDENTITIES_NAMESPACE, platform, ANY_ACCOUNT), IDENTITIES.dump_json(identities), ttl=WORLD_TTL
        )

    async def identities_for(self, platform: Platform) -> list[IdentityScript]:
        raw = await self._store.get(self._key(IDENTITIES_NAMESPACE, platform, ANY_ACCOUNT))
        return IDENTITIES.validate_json(raw) if raw is not None else []

    async def record(self, call: CallRecord) -> None:
        key = self._key(CALLS_NAMESPACE, call.platform, scope_of(call.account_id))
        async with self._store.client.pipeline(transaction=True) as pipeline:
            pipeline.rpush(key, CALL.dump_json(call))
            pipeline.ltrim(key, -MAX_RECORDED_CALLS, -1)
            pipeline.pexpire(key, TTL_MILLISECONDS)
            await pipeline.execute()

    async def calls(self, platform: Platform, account_id: UUID | None) -> list[CallRecord]:
        key = self._key(CALLS_NAMESPACE, platform, scope_of(account_id))
        raw: list[bytes | str] = await self._store.client.lrange(key, 0, -1)
        return [CALL.validate_json(item) for item in raw]
