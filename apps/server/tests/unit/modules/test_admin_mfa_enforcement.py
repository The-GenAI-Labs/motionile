from collections.abc import AsyncGenerator, MutableMapping, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from structlog.testing import capture_logs

from motionile.core.clock import FrozenClock
from motionile.core.config import AuthSettings
from motionile.core.db import Database
from motionile.core.errors import UnauthorizedError
from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.core.security.jwt import AccessTokens
from motionile.core.security.rbac import MfaEnrollmentRequiredError, PermissionDeniedError, Principal, PrincipalKind
from motionile.modules.access import EffectiveAccess, RequirePermission, admin_permission_keys, covers_admin_access
from motionile.modules.access import dependencies as dependencies_module
from motionile.modules.access import service as service_module
from motionile.modules.platform import MFA_REQUIRED_FOR_ADMINS_SETTING, SETTINGS

USER_ID = UUID(int=7)
ADMIN_PERMISSIONS = frozenset({"users.manage", "settings.manage"})


class NullDatabase(Database):
    def __init__(self) -> None:
        pass

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession]:
        async with AsyncSession() as session:
            yield session


class AccessWorld:
    def __init__(self) -> None:
        self.roles: frozenset[str] = frozenset({"user", "admin"})
        self.permissions: frozenset[str] = frozenset({"jobs.read", "users.manage"})
        self.mfa_required = True
        self.admin_lookups = 0

    async def resolve_access(self, session: AsyncSession, redis: RedisStore, user_id: UUID) -> EffectiveAccess:
        del session, redis, user_id
        return EffectiveAccess(self.roles, self.permissions)

    async def admin_permission_keys(self, session: AsyncSession, redis: RedisStore) -> frozenset[str]:
        del session, redis
        self.admin_lookups += 1
        return ADMIN_PERMISSIONS

    async def admin_mfa_required(self, session: AsyncSession, redis: RedisStore) -> bool:
        del session, redis
        return self.mfa_required


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> AccessWorld:
    access = AccessWorld()
    monkeypatch.setattr(dependencies_module, "resolve_access", access.resolve_access)
    monkeypatch.setattr(dependencies_module, "admin_permission_keys", access.admin_permission_keys)
    monkeypatch.setattr(dependencies_module, "admin_mfa_required", access.admin_mfa_required)
    return access


@pytest.fixture
def redis() -> RedisStore:
    return RedisStore(FakeRedis(), RedisKeyBuilder("test"))


def user(*, mfa: bool, kind: PrincipalKind = PrincipalKind.USER) -> Principal:
    return Principal(kind=kind, user_id=USER_ID, session_id=UUID(int=8), mfa=mfa)


def admin_request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/v1/admin/users/42/suspend",
            "headers": [],
            "query_string": b"",
            "state": {"request_id": "req-1"},
        }
    )


def denials(logs: Sequence[MutableMapping[str, Any]]) -> list[MutableMapping[str, Any]]:
    return [entry for entry in logs if entry.get("event") == "authz.denied"]


@pytest.mark.usefixtures("world")
async def test_a_missing_permission_is_logged_as_an_authorization_denial(redis: RedisStore) -> None:
    with capture_logs() as logs, pytest.raises(PermissionDeniedError):
        await RequirePermission("settings.manage")(admin_request(), user(mfa=True), NullDatabase(), redis)

    assert denials(logs) == [
        {
            "event": "authz.denied",
            "log_level": "warning",
            "reason": "permission_denied",
            "route": "POST /v1/admin/users/42/suspend",
            "principal_kind": "user",
            "user_id": str(USER_ID),
            "permission": "settings.manage",
            "request_id": "req-1",
        }
    ]


@pytest.mark.usefixtures("world")
async def test_an_admin_permission_without_mfa_is_logged_with_its_reason(redis: RedisStore) -> None:
    with capture_logs() as logs, pytest.raises(MfaEnrollmentRequiredError):
        await RequirePermission("users.manage")(admin_request(), user(mfa=False), NullDatabase(), redis)

    [entry] = denials(logs)
    assert entry["reason"] == "mfa_enrollment_required"
    assert entry["permission"] == "users.manage"


@pytest.mark.usefixtures("world")
async def test_an_anonymous_request_is_logged_without_a_user(redis: RedisStore) -> None:
    with capture_logs() as logs, pytest.raises(UnauthorizedError):
        await RequirePermission("users.read")(admin_request(), None, NullDatabase(), redis)

    [entry] = denials(logs)
    assert entry["reason"] == "unauthenticated"
    assert entry["principal_kind"] == "anonymous"
    assert "user_id" not in entry


@pytest.mark.usefixtures("world")
async def test_a_granted_permission_logs_no_denial(redis: RedisStore) -> None:
    with capture_logs() as logs:
        await RequirePermission("users.manage")(admin_request(), user(mfa=True), NullDatabase(), redis)

    assert denials(logs) == []


async def test_an_admin_permission_without_mfa_is_refused_with_enrollment_required(
    world: AccessWorld, redis: RedisStore
) -> None:
    with pytest.raises(MfaEnrollmentRequiredError) as error:
        await RequirePermission("users.manage")(admin_request(), user(mfa=False), NullDatabase(), redis)

    assert error.value.code == "mfa_enrollment_required"
    assert error.value.status_code == 403
    assert world.admin_lookups == 1


async def test_an_admin_permission_with_mfa_is_granted(world: AccessWorld, redis: RedisStore) -> None:
    granted = await RequirePermission("users.manage")(admin_request(), user(mfa=True), NullDatabase(), redis)

    assert granted.mfa
    assert granted.permissions == world.permissions
    assert world.admin_lookups == 0


async def test_a_super_admin_without_mfa_is_refused(world: AccessWorld, redis: RedisStore) -> None:
    world.roles = frozenset({"super_admin"})
    world.permissions = frozenset()

    with pytest.raises(MfaEnrollmentRequiredError):
        await RequirePermission("settings.manage")(admin_request(), user(mfa=False), NullDatabase(), redis)


async def test_a_default_role_permission_needs_no_mfa(world: AccessWorld, redis: RedisStore) -> None:
    granted = await RequirePermission("jobs.read")(admin_request(), user(mfa=False), NullDatabase(), redis)

    assert not granted.mfa
    assert world.admin_lookups == 1


async def test_a_missing_permission_is_denied_before_mfa_is_considered(world: AccessWorld, redis: RedisStore) -> None:
    with pytest.raises(PermissionDeniedError):
        await RequirePermission("settings.manage")(admin_request(), user(mfa=False), NullDatabase(), redis)

    assert world.admin_lookups == 0


async def test_the_runtime_setting_can_switch_enforcement_off(world: AccessWorld, redis: RedisStore) -> None:
    world.mfa_required = False

    granted = await RequirePermission("users.manage")(admin_request(), user(mfa=False), NullDatabase(), redis)

    assert granted.user_id == USER_ID


async def test_api_keys_are_not_affected(world: AccessWorld, redis: RedisStore) -> None:
    principal = Principal(kind=PrincipalKind.API_KEY, user_id=USER_ID, api_key_id=UUID(int=9))

    granted = await RequirePermission("users.manage")(admin_request(), principal, NullDatabase(), redis)

    assert granted.api_key_id == UUID(int=9)
    assert world.admin_lookups == 0


async def test_admin_permissions_are_those_the_default_role_lacks_and_are_cached(
    monkeypatch: pytest.MonkeyPatch, redis: RedisStore
) -> None:
    queried: list[str] = []

    class FakeRepository:
        def __init__(self, session: AsyncSession) -> None:
            del session

        async def permissions_outside_role(self, role_key: str) -> list[str]:
            queried.append(role_key)
            return ["settings.manage", "users.manage"]

    monkeypatch.setattr(service_module, "AccessRepository", FakeRepository)
    async with NullDatabase().transaction() as session:
        first = await admin_permission_keys(session, redis)
        second = await admin_permission_keys(session, redis)

    assert first == second == ADMIN_PERMISSIONS
    assert queried == ["user"]


async def test_a_malformed_cache_entry_is_rebuilt(monkeypatch: pytest.MonkeyPatch, redis: RedisStore) -> None:
    class FakeRepository:
        def __init__(self, session: AsyncSession) -> None:
            del session

        async def permissions_outside_role(self, role_key: str) -> list[str]:
            del role_key
            return ["users.manage"]

    monkeypatch.setattr(service_module, "AccessRepository", FakeRepository)
    await redis.set(service_module.admin_permissions_cache_key(redis), '{"not": "a list"}', ttl=timedelta(minutes=1))
    async with NullDatabase().transaction() as session:
        keys = await admin_permission_keys(session, redis)

    assert keys == frozenset({"users.manage"})


ACTOR_ID = UUID(int=11)
TARGET_ID = UUID(int=12)


@pytest.mark.parametrize(
    ("actor", "target", "covered"),
    [
        (
            EffectiveAccess(frozenset({"super_admin"}), frozenset()),
            EffectiveAccess(frozenset({"super_admin"}), frozenset()),
            True,
        ),
        (
            EffectiveAccess(frozenset({"admin"}), ADMIN_PERMISSIONS),
            EffectiveAccess(frozenset({"super_admin"}), frozenset()),
            False,
        ),
        (
            EffectiveAccess(frozenset({"support"}), frozenset({"users.manage"})),
            EffectiveAccess(frozenset({"admin"}), ADMIN_PERMISSIONS),
            False,
        ),
        (
            EffectiveAccess(frozenset({"admin"}), ADMIN_PERMISSIONS),
            EffectiveAccess(frozenset({"support"}), frozenset({"users.manage", "jobs.read"})),
            True,
        ),
        (
            EffectiveAccess(frozenset({"support"}), frozenset({"users.manage"})),
            EffectiveAccess(frozenset({"user"}), frozenset({"jobs.read"})),
            True,
        ),
    ],
)
async def test_a_reset_needs_every_admin_permission_of_the_target(
    monkeypatch: pytest.MonkeyPatch, redis: RedisStore, actor: EffectiveAccess, target: EffectiveAccess, covered: bool
) -> None:
    access = {ACTOR_ID: actor, TARGET_ID: target}
    fresh: list[bool] = []

    async def resolve(
        session: AsyncSession, store: RedisStore, user_id: UUID, *, use_cache: bool = True
    ) -> EffectiveAccess:
        del session, store
        fresh.append(not use_cache)
        return access[user_id]

    async def admin_keys(session: AsyncSession, store: RedisStore) -> frozenset[str]:
        del session, store
        return ADMIN_PERMISSIONS

    monkeypatch.setattr(service_module, "resolve_access", resolve)
    monkeypatch.setattr(service_module, "admin_permission_keys", admin_keys)
    async with NullDatabase().transaction() as session:
        result = await covers_admin_access(session, redis, ACTOR_ID, TARGET_ID)

    assert result is covered
    assert fresh == [True, True]


def test_the_admin_mfa_setting_defaults_on_and_is_not_public() -> None:
    definition = SETTINGS[MFA_REQUIRED_FOR_ADMINS_SETTING]

    assert definition.default is True
    assert definition.public is False


async def test_access_tokens_carry_the_mfa_claim_and_default_to_false(redis: RedisStore) -> None:
    clock = FrozenClock(datetime(2026, 11, 14, tzinfo=UTC))
    tokens = AccessTokens(AuthSettings(), clock, redis)

    verified = await tokens.verify(tokens.issue(USER_ID, UUID(int=8), ["admin"], mfa=True))
    unverified = await tokens.verify(tokens.issue(USER_ID, UUID(int=8), ["admin"]))

    assert verified.mfa
    assert not unverified.mfa
