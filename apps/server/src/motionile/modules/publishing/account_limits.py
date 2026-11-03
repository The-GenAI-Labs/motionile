from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

import structlog
from pydantic import ValidationError

from motionile.core.clock import Clock
from motionile.core.errors import AppError, RateLimitedError
from motionile.core.redis import RedisKeyBuilder
from motionile.core.schemas import ResponseModel
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.exceptions import AccountNeedsReconnectError, PlatformUnavailableError
from motionile.modules.publishing.oauth import StateStore
from motionile.modules.publishing.providers import (
    ErrorClass,
    JsonValue,
    ProviderLimits,
    PublisherProvider,
    Stage,
    safe_external_url,
)
from motionile.modules.publishing.service import AccountsService

logger = structlog.get_logger(__name__)

LIMITS_NAMESPACE: Final = "publishing.limits"
LIMITS_TTL: Final = timedelta(seconds=45)
AUDITED_PLATFORMS: Final = frozenset({Platform.YOUTUBE, Platform.TIKTOK})
MAX_PROFILE_TEXT_CHARS: Final = 255
MAX_OPTIONS: Final = 20
MAX_OPTION_CHARS: Final = 60


class TikTokCreatorView(ResponseModel):
    nickname: str | None = None
    username: str | None = None
    avatar_url: str | None = None
    privacy_level_options: list[str]
    comment_disabled: bool
    duet_disabled: bool
    stitch_disabled: bool
    max_video_post_duration_sec: int | None = None


class InstagramQuotaView(ResponseModel):
    usage: int
    total: int
    duration_seconds: int


class AccountLimitsView(ResponseModel):
    account_id: UUID
    platform: Platform
    audited: bool | None = None
    max_duration_ms: int | None = None
    max_size_bytes: int | None = None
    remaining_posts: int | None = None
    resets_at: datetime | None = None
    privacy_options: list[str]
    creator: TikTokCreatorView | None = None
    quota: InstagramQuotaView | None = None
    fetched_at: datetime


def text_of(details: Mapping[str, JsonValue], key: str) -> str | None:
    value = details.get(key)
    return value[:MAX_PROFILE_TEXT_CHARS] if isinstance(value, str) and value else None


def flag_of(details: Mapping[str, JsonValue], key: str) -> bool:
    return details.get(key) is True


def count_of(details: Mapping[str, JsonValue], key: str) -> int | None:
    value = details.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def options_of(details: Mapping[str, JsonValue], key: str) -> list[str]:
    value = details.get(key)
    if not isinstance(value, list):
        return []
    return [item[:MAX_OPTION_CHARS] for item in value if isinstance(item, str)][:MAX_OPTIONS]


def creator_of(details: Mapping[str, JsonValue]) -> TikTokCreatorView | None:
    if "creatorPrivacyOptions" not in details:
        return None
    return TikTokCreatorView(
        nickname=text_of(details, "creatorNickname"),
        username=text_of(details, "creatorUsername"),
        avatar_url=safe_external_url(text_of(details, "creatorAvatarUrl")),
        privacy_level_options=options_of(details, "creatorPrivacyOptions"),
        comment_disabled=flag_of(details, "commentDisabled"),
        duet_disabled=flag_of(details, "duetDisabled"),
        stitch_disabled=flag_of(details, "stitchDisabled"),
        max_video_post_duration_sec=count_of(details, "maxVideoPostDurationSec"),
    )


def quota_of(details: Mapping[str, JsonValue]) -> InstagramQuotaView | None:
    usage = count_of(details, "quotaUsage")
    total = count_of(details, "quotaTotal")
    duration = count_of(details, "quotaDurationSeconds")
    if usage is None or total is None or duration is None:
        return None
    return InstagramQuotaView(usage=usage, total=total, duration_seconds=duration)


def limits_view(
    account_id: UUID, platform: Platform, limits: ProviderLimits, *, audited: bool, fetched_at: datetime
) -> AccountLimitsView:
    return AccountLimitsView(
        account_id=account_id,
        platform=platform,
        audited=audited if platform in AUDITED_PLATFORMS else None,
        max_duration_ms=limits.max_duration_ms,
        max_size_bytes=limits.max_size_bytes,
        remaining_posts=limits.remaining_posts,
        resets_at=limits.resets_at,
        privacy_options=list(limits.privacy_options)[:MAX_OPTIONS],
        creator=creator_of(limits.details) if platform is Platform.TIKTOK else None,
        quota=quota_of(limits.details) if platform is Platform.INSTAGRAM else None,
        fetched_at=fetched_at,
    )


class AccountLimitsService:
    def __init__(self, accounts: AccountsService, cache: StateStore, keys: RedisKeyBuilder, clock: Clock) -> None:
        self._accounts = accounts
        self._cache = cache
        self._keys = keys
        self._clock = clock

    async def read(self, user_id: UUID, account_id: UUID) -> AccountLimitsView:
        await self._accounts.require_live_account(user_id, account_id)
        key = self._keys.key(LIMITS_NAMESPACE, user_id, account_id)
        cached = await self._cached(key)
        if cached is not None:
            return cached
        view = await self._fetch(user_id, account_id)
        await self._cache.put(key, view.model_dump_json(by_alias=True).encode(), LIMITS_TTL)
        return view

    async def _cached(self, key: str) -> AccountLimitsView | None:
        raw = await self._cache.peek(key)
        if raw is None:
            return None
        try:
            return AccountLimitsView.model_validate_json(raw)
        except ValidationError:
            return None

    async def _fetch(self, user_id: UUID, account_id: UUID) -> AccountLimitsView:
        loaded = await self._accounts.runtime_context(user_id, account_id)
        provider = self._accounts.provider_of(loaded)
        try:
            limits = await provider.limits(loaded.context)
        except Exception as error:
            raise await self._failure(provider, user_id, loaded.account_id, loaded.platform, error) from None
        return limits_view(
            loaded.account_id,
            loaded.platform,
            limits,
            audited=provider.config.audited,
            fetched_at=self._clock.now(),
        )

    async def _failure(
        self, provider: PublisherProvider, user_id: UUID, account_id: UUID, platform: Platform, error: Exception
    ) -> AppError:
        classified = provider.classify_error(error, Stage.LIMITS)
        logger.warning("publishing.limits_failed", platform=platform.value, code=classified.code)
        if classified.error_class is ErrorClass.AUTH:
            await self._accounts.flag_failure(user_id, account_id, classified.code)
            return AccountNeedsReconnectError()
        if classified.error_class is ErrorClass.RATE_LIMITED:
            retry_after = classified.retry_after
            headers = {"Retry-After": str(max(int(retry_after.total_seconds()), 1))} if retry_after else None
            return RateLimitedError(
                "The platform is limiting requests; try again shortly.", code="platform_rate_limited", headers=headers
            )
        return PlatformUnavailableError(code="platform_unavailable")
