from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.resources import make_resources
from tests.fakes.settings import make_settings

from motionile.core.clock import FrozenClock
from motionile.core.errors import NotFoundError
from motionile.core.redis import RedisStore
from motionile.core.resources import Resources
from motionile.core.security.reauthentication import (
    REAUTHENTICATION_MAX_AGE,
    ReauthenticationRequiredError,
    RecentAuthentications,
)
from motionile.modules.users import User, UserContact
from motionile.modules.users.repository import UsersRepository
from motionile.modules.users.service import UsersService

USER_ID = UUID(int=31)
FAMILY = UUID(int=32)
CONTACT_ID = UUID(int=33)


class UnknownContactRepository(UsersRepository):
    def __init__(self) -> None:
        self.contact_lookups = 0

    async def get(self, user_id: UUID, *, lock: bool = False) -> User | None:
        del lock
        return User(id=user_id, name="Owner", status="active")

    async def contact(self, user_id: UUID, contact_id: UUID, *, lock: bool = False) -> UserContact | None:
        del user_id, contact_id, lock
        self.contact_lookups += 1
        return None


@pytest.fixture
async def resources() -> AsyncIterator[Resources]:
    built = make_resources(make_settings())
    await built.redis.aclose()
    redis = FakeRedis()
    built.redis = redis
    built.redis_store = RedisStore(redis, built.redis_store.keys)
    yield built
    await built.aclose()


def service_for(resources: Resources, repository: UnknownContactRepository) -> UsersService:
    service = UsersService(AsyncSession(), resources)
    service.repository = repository
    return service


def changes(service: UsersService) -> list[Callable[[], Awaitable[object]]]:
    return [
        lambda: service.request_contact(USER_ID, "new@example.com", family_id=FAMILY),
        lambda: service.set_primary_contact(USER_ID, CONTACT_ID, family_id=FAMILY),
        lambda: service.remove_contact(USER_ID, CONTACT_ID, family_id=FAMILY),
    ]


async def test_contact_changes_without_a_recent_authentication_are_refused_before_any_change(
    resources: Resources,
) -> None:
    repository = UnknownContactRepository()
    service = service_for(resources, repository)

    for change in changes(service):
        with pytest.raises(ReauthenticationRequiredError):
            await change()

    assert repository.contact_lookups == 0


async def test_a_stale_confirmation_is_refused(resources: Resources) -> None:
    await RecentAuthentications(resources.redis_store, resources.clock).record(FAMILY, "password")
    clock = resources.clock
    assert isinstance(clock, FrozenClock)
    clock.advance(REAUTHENTICATION_MAX_AGE + timedelta(seconds=1))
    service = service_for(resources, UnknownContactRepository())

    with pytest.raises(ReauthenticationRequiredError):
        await service.set_primary_contact(USER_ID, CONTACT_ID, family_id=FAMILY)


async def test_a_recent_confirmation_lets_the_change_proceed(resources: Resources) -> None:
    await RecentAuthentications(resources.redis_store, resources.clock).record(FAMILY, "otp")
    repository = UnknownContactRepository()
    service = service_for(resources, repository)

    with pytest.raises(NotFoundError):
        await service.set_primary_contact(USER_ID, CONTACT_ID, family_id=FAMILY)
    with pytest.raises(NotFoundError):
        await service.remove_contact(USER_ID, CONTACT_ID, family_id=FAMILY)

    assert repository.contact_lookups == 2


async def test_another_familys_confirmation_does_not_count(resources: Resources) -> None:
    await RecentAuthentications(resources.redis_store, resources.clock).record(UUID(int=34), "password")
    service = service_for(resources, UnknownContactRepository())

    with pytest.raises(ReauthenticationRequiredError):
        await service.remove_contact(USER_ID, CONTACT_ID, family_id=FAMILY)
