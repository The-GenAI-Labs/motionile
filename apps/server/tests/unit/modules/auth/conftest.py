from collections.abc import AsyncIterator
from ipaddress import ip_address
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.auth import (
    CURRENT_VERSIONS,
    AuthDatabase,
    AuthState,
    FakeAuthRepository,
    FakeMfaRepository,
    FakeUsersService,
    state_of,
)
from tests.fakes.resources import FIXED_NOW, make_resources
from tests.fakes.settings import make_settings

from motionile.core.clock import Clock, FrozenClock
from motionile.core.events import EventBus
from motionile.core.redis import RedisStore
from motionile.core.resources import Resources
from motionile.modules.access import EffectiveAccess
from motionile.modules.audit import AuditContext, AuditEvent
from motionile.modules.auth import mfa_service as mfa_service_module
from motionile.modules.auth import reauthentication as reauthentication_module
from motionile.modules.auth import service as service_module
from motionile.modules.auth.oauth import service as oauth_service_module
from motionile.modules.auth.runtime import AuthRuntime
from motionile.modules.auth.service import AuthService
from motionile.modules.notifications import Notification
from motionile.modules.users import ConsentService, ConsentVersions


async def fake_assign(session: AsyncSession, user_id: UUID) -> None:
    state_of(session).roles[user_id] = ["user"]


async def fake_roles(session: AsyncSession, user_id: UUID) -> list[str]:
    return state_of(session).roles.get(user_id, [])


async def fake_access(
    session: AsyncSession, redis_store: RedisStore, user_id: UUID, *, use_cache: bool = True
) -> EffectiveAccess:
    del redis_store, use_cache
    return EffectiveAccess(frozenset(state_of(session).roles.get(user_id, [])), frozenset())


SUPER_ADMIN = "super_admin"
ADMIN_ROLES = frozenset({"admin", SUPER_ADMIN})


async def fake_holds_admin_permission(session: AsyncSession, redis_store: RedisStore, user_id: UUID) -> bool:
    del redis_store
    return not ADMIN_ROLES.isdisjoint(state_of(session).roles.get(user_id, []))


async def fake_covers_admin_access(
    session: AsyncSession, redis_store: RedisStore, actor_id: UUID, target_id: UUID
) -> bool:
    del redis_store
    roles = state_of(session).roles
    actor = frozenset(roles.get(actor_id, []))
    target = frozenset(roles.get(target_id, []))
    if SUPER_ADMIN in actor:
        return True
    return SUPER_ADMIN not in target and target & ADMIN_ROLES <= actor


async def fake_admin_mfa_required(session: AsyncSession, redis_store: RedisStore) -> bool:
    del redis_store
    return state_of(session).admin_mfa_required


async def fake_audit(session: AsyncSession, event: AuditEvent, context: AuditContext | None = None) -> UUID:
    del context
    state_of(session).audit.append(event)
    return UUID(int=1)


def fake_consents(session: AsyncSession, redis: RedisStore, clock: Clock) -> ConsentService:
    del redis

    async def versions() -> ConsentVersions:
        return CURRENT_VERSIONS

    return ConsentService(state_of(session).consents, versions, clock)


class FakeWelcome:
    async def grant_once(self, session: AsyncSession, user_id: UUID) -> int:
        state = state_of(session)
        if user_id in state.welcomed:
            return 0
        state.welcomed.append(user_id)
        return 25


def fake_welcome(resources: Resources) -> FakeWelcome:
    del resources
    return FakeWelcome()


def fake_enqueue(resources: Resources, session: AsyncSession, message: Notification) -> None:
    del resources
    state_of(session).notifications.append(message)


@pytest.fixture
async def auth_service(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AuthService]:
    state = AuthState()
    resources = make_resources(make_settings(), clock=FrozenClock(FIXED_NOW))
    await resources.redis.aclose()
    redis = FakeRedis()
    resources.redis = redis
    resources.redis_store = RedisStore(redis, resources.redis_store.keys)
    original_database = resources.database
    resources.database = AuthDatabase(state)
    resources.events = EventBus()
    for module in (service_module, oauth_service_module):
        monkeypatch.setattr(module, "AuthRepository", FakeAuthRepository)
        monkeypatch.setattr(module, "UsersService", FakeUsersService)
        monkeypatch.setattr(module, "assign_default_role", fake_assign)
        monkeypatch.setattr(module, "welcome_credits_for", fake_welcome)
    monkeypatch.setattr(service_module, "consent_service_for", fake_consents)
    monkeypatch.setattr(service_module, "roles_for_user", fake_roles)
    monkeypatch.setattr(service_module, "resolve_access", fake_access)
    monkeypatch.setattr(service_module, "record", fake_audit)
    monkeypatch.setattr(service_module, "enqueue_notification", fake_enqueue)
    monkeypatch.setattr(service_module, "MfaRepository", FakeMfaRepository)
    monkeypatch.setattr(mfa_service_module, "MfaRepository", FakeMfaRepository)
    monkeypatch.setattr(mfa_service_module, "UsersService", FakeUsersService)
    monkeypatch.setattr(mfa_service_module, "holds_admin_permission", fake_holds_admin_permission)
    monkeypatch.setattr(mfa_service_module, "admin_mfa_required", fake_admin_mfa_required)
    monkeypatch.setattr(mfa_service_module, "covers_admin_access", fake_covers_admin_access)
    monkeypatch.setattr(reauthentication_module, "AuthRepository", FakeAuthRepository)
    monkeypatch.setattr(reauthentication_module, "MfaRepository", FakeMfaRepository)
    monkeypatch.setattr(reauthentication_module, "UsersService", FakeUsersService)
    service = AuthService(
        AuthRuntime(resources), AuditContext(ip=ip_address("203.0.113.1"), user_agent="Firefox/143 Windows")
    )
    yield service
    resources.database = original_database
    await resources.aclose()


@pytest.fixture
def auth_state(auth_service: AuthService) -> AuthState:
    database = auth_service.resources.database
    assert isinstance(database, AuthDatabase)
    return database.state


@pytest.fixture
def auth_clock(auth_service: AuthService) -> FrozenClock:
    clock = auth_service.resources.clock
    assert isinstance(clock, FrozenClock)
    return clock
