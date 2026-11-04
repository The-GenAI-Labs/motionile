from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.trust import ConsentWorld

from motionile.core.clock import FrozenClock
from motionile.core.ids import new_id
from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.modules.users import (
    AccountLimits,
    ConsentOrigin,
    ConsentService,
    ConsentVersionOutdatedError,
    ConsentVersions,
    WelcomeCredits,
)
from motionile.modules.users.schemas import ConsentAcceptRequest
from motionile.modules.users.welcome import welcome_key

NOW = datetime(2026, 11, 4, 9, 0, tzinfo=UTC)
USER = new_id()
ORIGIN = ConsentOrigin(ip="203.0.113.9", user_agent="Firefox/143")


def consents(world: ConsentWorld, versions: list[ConsentVersions], clock: FrozenClock) -> ConsentService:
    async def read() -> ConsentVersions:
        return versions[0]

    return ConsentService(world, read, clock)


async def test_registration_records_both_documents_with_origin_and_context() -> None:
    world = ConsentWorld()
    service = consents(world, [ConsentVersions("2026-11-04", "2026-11-04")], FrozenClock(NOW))

    recorded = await service.record(USER, ConsentVersions("2026-11-04", "2026-11-04"), "registration", ORIGIN)

    assert recorded == 2
    assert {(row.document, row.version, row.context) for row in world.rows} == {
        ("terms", "2026-11-04", "registration"),
        ("privacy", "2026-11-04", "registration"),
    }
    assert all(row.ip == "203.0.113.9" and row.accepted_at == NOW for row in world.rows)
    assert not await service.required(USER)


async def test_an_outdated_version_is_refused_with_the_current_versions() -> None:
    service = consents(ConsentWorld(), [ConsentVersions("2026-12-01", "2026-11-04")], FrozenClock(NOW))

    with pytest.raises(ConsentVersionOutdatedError) as raised:
        await service.require_current("2026-11-04", "2026-11-04")

    assert raised.value.extensions == {"currentTermsVersion": "2026-12-01", "currentPrivacyVersion": "2026-11-04"}


async def test_a_new_terms_version_requires_reacceptance_of_only_that_document() -> None:
    clock = FrozenClock(NOW)
    world = ConsentWorld()
    versions = [ConsentVersions("2026-11-04", "2026-11-04")]
    service = consents(world, versions, clock)
    await service.record(USER, versions[0], "registration", ORIGIN)
    versions[0] = ConsentVersions("2026-12-01", "2026-11-04")
    clock.advance(timedelta(days=30))

    assert await service.required(USER)
    added = await service.accept(
        USER, ConsentAcceptRequest(terms_version="2026-12-01", privacy_version="2026-11-04"), ORIGIN
    )

    assert added == 1
    status = await service.status(USER)
    assert status.required is False
    assert next((item.document, item.version, item.context) for item in status.accepted) == (
        "terms",
        "2026-12-01",
        "reacceptance",
    )


async def test_a_user_without_any_consent_must_accept() -> None:
    service = consents(ConsentWorld(), [ConsentVersions("a", "b")], FrozenClock(NOW))

    assert await service.required(new_id())


def limits(clock: FrozenClock) -> AccountLimits:
    return AccountLimits(RedisStore(FakeRedis(), RedisKeyBuilder("test")), clock)


async def test_an_account_limit_expires_by_itself_and_can_be_lifted() -> None:
    clock = FrozenClock(NOW)
    store = limits(clock)

    applied = await store.apply(USER, timedelta(hours=2), source="moderator")

    assert applied.until == NOW + timedelta(hours=2)
    active = await store.active(USER)
    assert active is not None
    assert active.source == "moderator"
    clock.advance(timedelta(hours=2, seconds=1))
    assert await store.active(USER) is None
    await store.apply(USER, timedelta(hours=1), source="velocity_detector")
    assert await store.lift(USER)
    assert await store.active(USER) is None
    assert not await store.lift(USER)


async def test_a_shorter_limit_never_shortens_a_longer_one() -> None:
    clock = FrozenClock(NOW)
    store = limits(clock)
    await store.apply(USER, timedelta(hours=24), source="moderator")

    kept = await store.apply(USER, timedelta(hours=1), source="velocity_detector")

    assert kept.until == NOW + timedelta(hours=24)
    assert kept.source == "moderator"


class Ledger:
    def __init__(self) -> None:
        self.keys: dict[str, int] = {}

    async def grant(self, session: AsyncSession, user_id: UUID, amount: int, key: str) -> bool:
        del session, user_id
        if key in self.keys:
            return self.keys[key] == amount
        self.keys[key] = amount
        return True


def welcome(amount: int, ledger: Ledger) -> WelcomeCredits:
    async def read(session: AsyncSession) -> int:
        del session
        return amount

    return WelcomeCredits(read, ledger.grant)


async def test_welcome_credits_are_granted_once_per_user_under_a_fixed_key() -> None:
    ledger = Ledger()

    first = await welcome(50, ledger).grant_once(AsyncSession(), USER)
    await welcome(50, ledger).grant_once(AsyncSession(), USER)

    assert first == 50
    assert ledger.keys == {welcome_key(USER): 50}
    assert welcome_key(USER) == f"welcome:{USER}"


async def test_a_changed_amount_never_grants_a_second_lot() -> None:
    ledger = Ledger()
    await welcome(50, ledger).grant_once(AsyncSession(), USER)

    second = await welcome(80, ledger).grant_once(AsyncSession(), USER)

    assert second == 0
    assert ledger.keys == {welcome_key(USER): 50}


async def test_zero_welcome_credits_disables_the_grant() -> None:
    ledger = Ledger()

    assert await welcome(0, ledger).grant_once(AsyncSession(), USER) == 0
    assert ledger.keys == {}
