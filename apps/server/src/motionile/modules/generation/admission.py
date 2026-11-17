from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.alerts import raise_alert
from motionile.core.clock import Clock
from motionile.core.metrics import MetricValue, emitter
from motionile.core.redis import RedisStore
from motionile.modules.generation.admission_repository import DailyUsage, SqlAdmissionRepository
from motionile.modules.generation.exceptions import (
    AccountLimitedError,
    DailyCreditLimitReachedError,
    DailyJobLimitReachedError,
    GenerationPausedError,
)
from motionile.modules.generation.runtime_settings import RuntimeSettings
from motionile.modules.users import AccountLimitLookup

DAILY_JOBS_SETTING: Final = "limits.user_daily_jobs"
DAILY_CREDITS_SETTING: Final = "limits.user_daily_credits"
SPEND_CAP_SETTING: Final = "limits.llm_daily_spend_micros_usd"
SPEND_NAMESPACE: Final = "generation.llm_spend"
ALERT_NAMESPACE: Final = "generation.spend_cap_alert"
SPEND_CACHE_TTL: Final = timedelta(seconds=60)
ALERT_TTL: Final = timedelta(hours=26)
SPEND_ALERT: Final = "generation.llm_spend_cap_reached"
ONE_DAY: Final = timedelta(days=1)

logger = structlog.get_logger(__name__)


class JobAdmission(Protocol):
    async def admit(self, session: AsyncSession, user_id: UUID, amount: int, *, counts_as_job: bool = True) -> None: ...


class AdmissionStore(Protocol):
    async def daily_usage(self, user_id: UUID, since: datetime) -> DailyUsage: ...

    async def spend_since(self, since: datetime) -> int: ...


class SpendCache(Protocol):
    async def spent(self, day: str) -> int | None: ...

    async def remember(self, day: str, micros: int) -> None: ...

    async def first_alert(self, day: str) -> bool: ...


type AdmissionStoreFactory = Callable[[AsyncSession], AdmissionStore]
type AlertSink = Callable[[str, int, int], None]
type DailyUsageSource = Callable[[AsyncSession, UUID, datetime], Awaitable[DailyUsage]]


class DailyUsageSources:
    def __init__(self) -> None:
        self._sources: dict[str, DailyUsageSource] = {}

    def register(self, name: str, source: DailyUsageSource) -> None:
        if name in self._sources:
            raise ValueError(f"daily usage source {name!r} already exists")
        self._sources[name] = source

    def names(self) -> tuple[str, ...]:
        return tuple(self._sources)

    async def total(self, session: AsyncSession, user_id: UUID, since: datetime) -> DailyUsage:
        jobs = spent = 0
        for source in self._sources.values():
            usage = await source(session, user_id, since)
            jobs += usage.jobs
            spent += usage.credits
        return DailyUsage(jobs=jobs, credits=spent)


daily_usage_sources = DailyUsageSources()


@dataclass(frozen=True, slots=True)
class AdmissionStatus:
    paused: bool
    resets_at: datetime
    daily_jobs_limit: int
    daily_jobs_used: int
    daily_credits_limit: int
    daily_credits_used: int
    limited_until: datetime | None

    @property
    def remaining_jobs(self) -> int | None:
        return max(0, self.daily_jobs_limit - self.daily_jobs_used) if self.daily_jobs_limit > 0 else None

    @property
    def remaining_credits(self) -> int | None:
        return max(0, self.daily_credits_limit - self.daily_credits_used) if self.daily_credits_limit > 0 else None


def utc_day_start(at: datetime) -> datetime:
    current = at.astimezone(UTC)
    return current.replace(hour=0, minute=0, second=0, microsecond=0)


def day_label(start: datetime) -> str:
    return start.strftime("%Y%m%d")


def alert_spend_cap(day: str, spent: int, cap: int) -> None:
    raise_alert(SPEND_ALERT, day=day, spent_micros_usd=spent, cap_micros_usd=cap)
    emitter.emit({"Service": "generation"}, [MetricValue("GenerationPaused", 1)])


class RedisSpendCache:
    def __init__(self, store: RedisStore) -> None:
        self._store = store

    async def spent(self, day: str) -> int | None:
        raw = await self._store.get(self._store.keys.key(SPEND_NAMESPACE, day))
        return int(raw) if raw is not None and raw.isdigit() else None

    async def remember(self, day: str, micros: int) -> None:
        await self._store.set(self._store.keys.key(SPEND_NAMESPACE, day), str(micros), ttl=SPEND_CACHE_TTL)

    async def first_alert(self, day: str) -> bool:
        return await self._store.set_if_absent(self._store.keys.key(ALERT_NAMESPACE, day), b"1", ttl=ALERT_TTL)


class CapsAdmission:
    def __init__(  # noqa: PLR0913
        self,
        *,
        settings: RuntimeSettings,
        limits: AccountLimitLookup,
        spend: SpendCache,
        clock: Clock,
        store_factory: AdmissionStoreFactory = SqlAdmissionRepository,
        alert: AlertSink = alert_spend_cap,
        sources: DailyUsageSources = daily_usage_sources,
    ) -> None:
        self._sources = sources
        self._settings = settings
        self._limits = limits
        self._spend = spend
        self._clock = clock
        self._store_factory = store_factory
        self._alert = alert

    async def admit(self, session: AsyncSession, user_id: UUID, amount: int, *, counts_as_job: bool = True) -> None:
        now = self._clock.now()
        limit = await self._limits.active(user_id)
        if limit is not None:
            raise AccountLimitedError(limit.until)
        start = utc_day_start(now)
        resets_at = start + ONE_DAY
        if await self.paused(session):
            raise GenerationPausedError(resets_at, now)
        jobs_limit = await self._settings.integer(session, DAILY_JOBS_SETTING)
        credits_limit = await self._settings.integer(session, DAILY_CREDITS_SETTING)
        if jobs_limit <= 0 and credits_limit <= 0:
            return
        usage = await self._usage(session, user_id, start)
        if counts_as_job and 0 < jobs_limit <= usage.jobs:
            raise DailyJobLimitReachedError(limit=jobs_limit, resets_at=resets_at, now=now)
        if credits_limit > 0 and usage.credits + amount > credits_limit:
            raise DailyCreditLimitReachedError(
                limit=credits_limit, used=usage.credits, requested=amount, resets_at=resets_at, now=now
            )

    async def _usage(self, session: AsyncSession, user_id: UUID, since: datetime) -> DailyUsage:
        jobs = await self._store_factory(session).daily_usage(user_id, since)
        others = await self._sources.total(session, user_id, since)
        return DailyUsage(jobs=jobs.jobs + others.jobs, credits=jobs.credits + others.credits)

    async def paused(self, session: AsyncSession) -> bool:
        cap = await self._settings.integer(session, SPEND_CAP_SETTING)
        if cap <= 0:
            return False
        start = utc_day_start(self._clock.now())
        day = day_label(start)
        spent = await self._spend.spent(day)
        if spent is None:
            spent = await self._store_factory(session).spend_since(start)
            await self._spend.remember(day, spent)
        if spent < cap:
            return False
        if await self._spend.first_alert(day):
            logger.warning("generation.paused_by_spend_cap", spent_micros_usd=spent, cap_micros_usd=cap)
            self._alert(day, spent, cap)
        return True

    async def status(self, session: AsyncSession, user_id: UUID) -> AdmissionStatus:
        now = self._clock.now()
        start = utc_day_start(now)
        limit = await self._limits.active(user_id)
        usage = await self._usage(session, user_id, start)
        return AdmissionStatus(
            paused=await self.paused(session),
            resets_at=start + ONE_DAY,
            daily_jobs_limit=await self._settings.integer(session, DAILY_JOBS_SETTING),
            daily_jobs_used=usage.jobs,
            daily_credits_limit=await self._settings.integer(session, DAILY_CREDITS_SETTING),
            daily_credits_used=usage.credits,
            limited_until=limit.until if limit is not None else None,
        )
