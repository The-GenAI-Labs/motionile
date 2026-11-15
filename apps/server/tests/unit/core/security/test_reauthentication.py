import json
from datetime import timedelta
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis
from tests.fakes.resources import FIXED_NOW

from motionile.core.clock import FrozenClock
from motionile.core.errors import UnauthorizedError
from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.core.security.rbac import Principal, PrincipalKind
from motionile.core.security.reauthentication import (
    REAUTHENTICATION_MAX_AGE,
    ReauthenticationRequiredError,
    RecentAuthentications,
)

FAMILY = UUID(int=21)
OTHER_FAMILY = UUID(int=22)


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(FIXED_NOW)


@pytest.fixture
def recent(clock: FrozenClock) -> RecentAuthentications:
    return RecentAuthentications(RedisStore(FakeRedis(), RedisKeyBuilder("test")), clock)


def session_of(family_id: UUID | None) -> Principal:
    return Principal(kind=PrincipalKind.USER, user_id=UUID(int=1), session_id=family_id)


async def test_a_recorded_proof_lasts_ten_minutes_for_its_family_only(
    recent: RecentAuthentications, clock: FrozenClock
) -> None:
    recorded = await recent.record(FAMILY, "password")

    assert recorded.expires_at == FIXED_NOW + REAUTHENTICATION_MAX_AGE
    assert (await recent.require(session_of(FAMILY))).proof == "password"
    with pytest.raises(ReauthenticationRequiredError):
        await recent.require(session_of(OTHER_FAMILY))
    clock.advance(REAUTHENTICATION_MAX_AGE - timedelta(microseconds=1))
    assert await recent.current(FAMILY) is not None
    clock.advance(timedelta(microseconds=1))
    assert await recent.current(FAMILY) is None


async def test_the_key_expires_with_the_proof_and_names_no_secret(recent: RecentAuthentications) -> None:
    await recent.record(FAMILY, "otp")

    key = recent.key(FAMILY)
    ttl = await recent.store.remaining_ttl(key)
    raw = await recent.store.get(key)

    assert key.endswith(str(FAMILY))
    assert ttl is not None
    assert timedelta(minutes=9) < ttl <= REAUTHENTICATION_MAX_AGE
    assert raw is not None
    stored = json.loads(raw)
    assert set(stored) == {"at", "proof"}
    assert stored["proof"] == "otp"


async def test_a_malformed_record_counts_as_no_proof(recent: RecentAuthentications) -> None:
    await recent.store.set(recent.key(FAMILY), "not json", ttl=REAUTHENTICATION_MAX_AGE)

    assert await recent.current(FAMILY) is None
    with pytest.raises(ReauthenticationRequiredError):
        await recent.require(session_of(FAMILY))


async def test_forgetting_a_family_removes_its_proof(recent: RecentAuthentications) -> None:
    await recent.record(FAMILY, "totp")

    await recent.forget(FAMILY)

    assert await recent.current(FAMILY) is None


async def test_a_principal_without_a_session_is_unauthenticated(recent: RecentAuthentications) -> None:
    with pytest.raises(UnauthorizedError) as error:
        await recent.require(session_of(None))

    assert error.value.code == "unauthenticated"


def test_the_problem_is_stable() -> None:
    error = ReauthenticationRequiredError()

    assert error.status_code == 403
    assert error.code == "reauthentication_required"
    assert error.extensions == {"maxAgeSeconds": 600}
