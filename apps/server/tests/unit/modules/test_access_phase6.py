from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import FrozenClock
from motionile.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.core.security.rbac import Principal, PrincipalKind
from motionile.core.security.reauthentication import ReauthenticationRequiredError, RecentAuthentications
from motionile.modules.access.repository import AccessRepository
from motionile.modules.access.schemas import RoleCreateRequest, RoleUpdateRequest
from motionile.modules.access.service import AccessService, EffectiveAccess

FAMILY = UUID("0199eb00-0000-7000-8000-0000000000f1")
ACTOR = UUID("0199eb00-0000-7000-8000-000000000001")
TARGET = UUID("0199eb00-0000-7000-8000-000000000002")
ROLE = UUID("0199eb00-0000-7000-8000-000000000003")
CLOCK = FrozenClock(datetime(2026, 11, 16, 12, 0, tzinfo=UTC))


def principal(user_id: UUID, family_id: UUID | None = FAMILY) -> Principal:
    return Principal(kind=PrincipalKind.USER, user_id=user_id, session_id=family_id)


def recent_authentications() -> RecentAuthentications:
    return RecentAuthentications(RedisStore(FakeRedis(), RedisKeyBuilder("test")), CLOCK)


async def proven(recent: RecentAuthentications, family_id: UUID = FAMILY) -> RecentAuthentications:
    await recent.record(family_id, "totp")
    return recent


def service(recent: RecentAuthentications | None = None) -> AccessService:
    return AccessService(cast("AsyncSession", SimpleNamespace()), cast("RedisStore", SimpleNamespace()), recent)


def untouched_repository() -> AccessRepository:
    return cast("AccessRepository", SimpleNamespace(role=AsyncMock(side_effect=AssertionError("role read"))))


def test_permission_keys_reject_unknown_and_duplicate_values() -> None:
    access = service()
    with pytest.raises(ValidationAppError) as unknown:
        access.validated_permissions(["unknown.manage"])
    with pytest.raises(ValidationAppError) as duplicate:
        access.validated_permissions(["users.read", "users.read"])
    assert unknown.value.code == "invalid_permissions"
    assert duplicate.value.code == "invalid_permissions"


@pytest.mark.asyncio
async def test_admin_cannot_grant_permissions_they_do_not_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    access = service()
    actor = principal(UUID("0199eb00-0000-7000-8000-000000000001"))
    monkeypatch.setattr(
        access,
        "effective",
        AsyncMock(return_value=EffectiveAccess(frozenset({"admin"}), frozenset({"users.read"}))),
    )
    with pytest.raises(ForbiddenError) as error:
        await access.ensure_actor_can_grant(actor, {"roles.manage"})
    assert error.value.code == "permission_escalation"


@pytest.mark.asyncio
async def test_super_admin_cannot_remove_their_own_role() -> None:
    access = service(await proven(recent_authentications()))
    actor_id = UUID("0199eb00-0000-7000-8000-000000000001")
    role_id = UUID("0199eb00-0000-7000-8000-000000000002")
    access.repository = cast(
        "AccessRepository", SimpleNamespace(role=AsyncMock(return_value=SimpleNamespace(key="super_admin")))
    )
    with pytest.raises(ConflictError) as error:
        await access.remove(principal(actor_id), actor_id, role_id)
    assert error.value.code == "self_super_admin_removal"


@pytest.mark.asyncio
async def test_last_super_admin_cannot_be_removed() -> None:
    access = service(await proven(recent_authentications()))
    actor_id = UUID("0199eb00-0000-7000-8000-000000000001")
    target_id = UUID("0199eb00-0000-7000-8000-000000000002")
    role_id = UUID("0199eb00-0000-7000-8000-000000000003")
    access.repository = cast(
        "AccessRepository",
        SimpleNamespace(
            role=AsyncMock(return_value=SimpleNamespace(key="super_admin")),
            count_role_key=AsyncMock(return_value=1),
        ),
    )
    with pytest.raises(ConflictError) as error:
        await access.remove(principal(actor_id), target_id, role_id)
    assert error.value.code == "last_super_admin"


@pytest.mark.asyncio
async def test_every_role_change_needs_a_recent_proof_before_reading_anything() -> None:
    create = RoleCreateRequest.model_validate({"key": "editors", "name": "Editors", "permissions": ["users.read"]})
    update = RoleUpdateRequest.model_validate({"name": "Editors"})
    for recent in (None, recent_authentications(), await proven(recent_authentications(), TARGET)):
        access = service(recent)
        access.repository = untouched_repository()
        actor = principal(ACTOR)
        with pytest.raises(ReauthenticationRequiredError):
            await access.create_role(actor, create)
        with pytest.raises(ReauthenticationRequiredError):
            await access.update_role(actor, ROLE, update)
        with pytest.raises(ReauthenticationRequiredError):
            await access.delete_role(actor, ROLE)
        with pytest.raises(ReauthenticationRequiredError):
            await access.assign(actor, TARGET, ROLE)
        with pytest.raises(ReauthenticationRequiredError):
            await access.remove(actor, TARGET, ROLE)


@pytest.mark.asyncio
async def test_a_role_change_proof_expires_after_ten_minutes() -> None:
    clock = FrozenClock(datetime(2026, 11, 16, 12, 0, tzinfo=UTC))
    recent = RecentAuthentications(RedisStore(FakeRedis(), RedisKeyBuilder("test")), clock)
    await recent.record(FAMILY, "sign_in")
    access = service(recent)
    access.repository = cast("AccessRepository", SimpleNamespace(role=AsyncMock(return_value=None)))
    with pytest.raises(NotFoundError) as missing:
        await access.assign(principal(ACTOR), TARGET, ROLE)
    assert missing.value.code == "role_not_found"
    clock.advance(timedelta(minutes=10, seconds=1))
    with pytest.raises(ReauthenticationRequiredError):
        await access.assign(principal(ACTOR), TARGET, ROLE)
