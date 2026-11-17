from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.trust import FakeLimiter
from tests.unit.modules.generation.support import Harness as GenerationHarness

from motionile.core.clock import FrozenClock
from motionile.core.ids import new_id
from motionile.modules.generation import (
    AccountLimitedError,
    CapsAdmission,
    DailyCreditLimitReachedError,
    DailyJobLimitReachedError,
    DailyUsageSource,
    DailyUsageSources,
    GenerationPausedError,
    RuntimeSettings,
)
from motionile.modules.generation.admission_repository import DailyUsage
from motionile.modules.platform import SettingValue

NOW = datetime(2026, 11, 4, 18, 30, tzinfo=UTC)
USER = new_id()
MIDNIGHT = datetime(2026, 11, 5, tzinfo=UTC)


@dataclass
class Reader:
    values: dict[str, SettingValue] = field(
        default_factory=lambda: {
            "limits.user_daily_jobs": 3,
            "limits.user_daily_credits": 100,
            "limits.llm_daily_spend_micros_usd": 0,
        }
    )

    async def value(self, session: AsyncSession, key: str) -> SettingValue:
        del session
        return self.values[key]


@dataclass
class Store:
    usage: DailyUsage = field(default_factory=lambda: DailyUsage(jobs=0, credits=0))
    spent: int = 0
    since: list[datetime] = field(default_factory=list[datetime])
    spend_reads: int = 0

    async def daily_usage(self, user_id: UUID, since: datetime) -> DailyUsage:
        del user_id
        self.since.append(since)
        return self.usage

    async def spend_since(self, since: datetime) -> int:
        self.since.append(since)
        self.spend_reads += 1
        return self.spent


@dataclass
class Cache:
    values: dict[str, int] = field(default_factory=dict[str, int])
    alerted: set[str] = field(default_factory=set[str])

    async def spent(self, day: str) -> int | None:
        return self.values.get(day)

    async def remember(self, day: str, micros: int) -> None:
        self.values[day] = micros

    async def first_alert(self, day: str) -> bool:
        if day in self.alerted:
            return False
        self.alerted.add(day)
        return True


@dataclass
class Harness:
    clock: FrozenClock
    reader: Reader
    store: Store
    cache: Cache
    limiter: FakeLimiter
    alerts: list[tuple[str, int, int]]
    admission: CapsAdmission
    sources: DailyUsageSources


def build() -> Harness:
    clock = FrozenClock(NOW)
    reader = Reader()
    store = Store()
    cache = Cache()
    limiter = FakeLimiter(clock)
    alerts: list[tuple[str, int, int]] = []
    sources = DailyUsageSources()
    admission = CapsAdmission(
        settings=RuntimeSettings(reader),
        limits=limiter,
        spend=cache,
        clock=clock,
        store_factory=lambda _session: store,
        alert=lambda day, spent, cap: alerts.append((day, spent, cap)),
        sources=sources,
    )
    return Harness(clock, reader, store, cache, limiter, alerts, admission, sources)


def studio_source(usage: DailyUsage, seen: list[datetime]) -> DailyUsageSource:
    async def source(session: AsyncSession, user_id: UUID, since: datetime) -> DailyUsage:
        del session, user_id
        seen.append(since)
        return usage

    return source


async def test_registered_sources_count_toward_the_daily_credit_cap() -> None:
    harness = build()
    harness.store.usage = DailyUsage(jobs=0, credits=40)
    seen: list[datetime] = []
    harness.sources.register("studio", studio_source(DailyUsage(jobs=0, credits=50), seen))

    with pytest.raises(DailyCreditLimitReachedError) as raised:
        await harness.admission.admit(AsyncSession(), USER, 11)

    assert raised.value.extensions["remaining"] == 10
    assert seen == [datetime(2026, 11, 4, tzinfo=UTC)]


async def test_registered_jobs_count_but_a_spend_that_is_no_job_skips_the_job_cap() -> None:
    harness = build()
    harness.store.usage = DailyUsage(jobs=2, credits=0)
    harness.sources.register("studio", studio_source(DailyUsage(jobs=1, credits=0), []))

    with pytest.raises(DailyJobLimitReachedError):
        await harness.admission.admit(AsyncSession(), USER, 1)
    await harness.admission.admit(AsyncSession(), USER, 1, counts_as_job=False)

    status = await harness.admission.status(AsyncSession(), USER)
    assert status.daily_jobs_used == 3


def test_a_source_name_registers_once() -> None:
    sources = DailyUsageSources()
    sources.register("studio", studio_source(DailyUsage(jobs=0, credits=0), []))

    with pytest.raises(ValueError, match="already exists"):
        sources.register("studio", studio_source(DailyUsage(jobs=0, credits=0), []))


async def test_a_job_within_every_cap_is_admitted_and_counted_from_utc_midnight() -> None:
    harness = build()
    harness.store.usage = DailyUsage(jobs=2, credits=60)

    await harness.admission.admit(AsyncSession(), USER, 40)

    assert harness.store.since == [datetime(2026, 11, 4, tzinfo=UTC)]


async def test_the_daily_job_cap_refuses_with_the_reset_time() -> None:
    harness = build()
    harness.store.usage = DailyUsage(jobs=3, credits=0)

    with pytest.raises(DailyJobLimitReachedError) as raised:
        await harness.admission.admit(AsyncSession(), USER, 1)

    assert raised.value.extensions["resetsAt"] == MIDNIGHT.isoformat()
    assert raised.value.headers["Retry-After"] == str(int((MIDNIGHT - NOW).total_seconds()))


async def test_the_daily_credit_cap_counts_the_new_reservation() -> None:
    harness = build()
    harness.store.usage = DailyUsage(jobs=1, credits=70)

    with pytest.raises(DailyCreditLimitReachedError) as raised:
        await harness.admission.admit(AsyncSession(), USER, 31)

    assert raised.value.extensions["remaining"] == 30
    assert raised.value.extensions["requested"] == 31


async def test_zero_caps_mean_no_cap() -> None:
    harness = build()
    harness.reader.values.update({"limits.user_daily_jobs": 0, "limits.user_daily_credits": 0})
    harness.store.usage = DailyUsage(jobs=10_000, credits=10_000_000)

    await harness.admission.admit(AsyncSession(), USER, 500)

    assert harness.store.since == []


async def test_a_limited_account_is_refused_first() -> None:
    harness = build()
    await harness.limiter.apply(USER, timedelta(hours=24), source="moderator")

    with pytest.raises(AccountLimitedError) as raised:
        await harness.admission.admit(AsyncSession(), USER, 1)

    assert raised.value.extensions["limitedUntil"] == (NOW + timedelta(hours=24)).isoformat()


async def test_the_spend_cap_pauses_creation_alerts_once_and_caches_the_total() -> None:
    harness = build()
    harness.reader.values["limits.llm_daily_spend_micros_usd"] = 5_000_000
    harness.store.spent = 5_000_000

    with pytest.raises(GenerationPausedError):
        await harness.admission.admit(AsyncSession(), USER, 1)
    with pytest.raises(GenerationPausedError) as raised:
        await harness.admission.admit(AsyncSession(), USER, 1)

    assert raised.value.code == "generation_paused"
    assert raised.value.extensions["resumesAt"] == MIDNIGHT.isoformat()
    assert harness.alerts == [("20261104", 5_000_000, 5_000_000)]
    assert harness.store.spend_reads == 1


async def test_creation_resumes_on_the_next_utc_day() -> None:
    harness = build()
    harness.reader.values["limits.llm_daily_spend_micros_usd"] = 5_000_000
    harness.store.spent = 6_000_000
    with pytest.raises(GenerationPausedError):
        await harness.admission.admit(AsyncSession(), USER, 1)

    harness.clock.set(MIDNIGHT + timedelta(minutes=1))
    harness.store.spent = 0

    await harness.admission.admit(AsyncSession(), USER, 1)


async def test_raising_the_cap_resumes_creation() -> None:
    harness = build()
    harness.reader.values["limits.llm_daily_spend_micros_usd"] = 5_000_000
    harness.store.spent = 5_500_000
    with pytest.raises(GenerationPausedError):
        await harness.admission.admit(AsyncSession(), USER, 1)

    harness.reader.values["limits.llm_daily_spend_micros_usd"] = 6_000_000

    await harness.admission.admit(AsyncSession(), USER, 1)


async def test_the_status_reports_the_remaining_daily_allowance() -> None:
    harness = build()
    harness.store.usage = DailyUsage(jobs=1, credits=25)

    status = await harness.admission.status(AsyncSession(), USER)

    assert status.paused is False
    assert status.remaining_jobs == 2
    assert status.remaining_credits == 75
    assert status.resets_at == MIDNIGHT


async def test_the_service_asks_the_admission_guard_before_reserving(
    harness: GenerationHarness,
) -> None:
    await harness.fund(500)

    view = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())

    assert harness.admission.calls == [(harness.user_id, view.credits_estimated)]


async def test_a_refused_admission_reserves_nothing_and_creates_no_job(harness: GenerationHarness) -> None:
    await harness.fund(500)
    harness.admission.refusal = GenerationPausedError(MIDNIGHT, NOW)

    with pytest.raises(GenerationPausedError):
        await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())

    assert harness.wallet() == (500, 0)
    assert harness.dispatch.runs == []
