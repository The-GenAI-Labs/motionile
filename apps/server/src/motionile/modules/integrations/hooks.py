from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.events import event_bus
from motionile.core.resources import Resources, build_resources
from motionile.modules.auth import SessionsRevokedEverywhere
from motionile.modules.generation import job_settlement_hooks
from motionile.modules.integrations.cache import PrincipalCache
from motionile.modules.integrations.domain import IntegrationsConfig, RevokeReason
from motionile.modules.integrations.models import ApiKey, McpClient, McpGrant
from motionile.modules.integrations.repository import SqlIntegrationsRepository
from motionile.modules.integrations.revocation import revoke_user
from motionile.modules.publishing import publication_settlement_hooks
from motionile.modules.users import UserDeletionRequested, UserSuspended, export_registry, purge_registry

HOOK_NAME: Final = "integrations"
DELETION_SUBSCRIPTION_NAME: Final = "integrations.revoke_for_deleted_user"
SUSPENSION_SUBSCRIPTION_NAME: Final = "integrations.revoke_for_suspended_user"
SESSIONS_SUBSCRIPTION_NAME: Final = "integrations.revoke_after_sessions_revoked"
JOB_REFERENCE: Final = "job"
PUBLICATION_REFERENCE: Final = "publication"


def stamp(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def grant_record(grant: McpGrant, client: McpClient) -> dict[str, Any]:
    return {
        "id": str(grant.id),
        "client_name": client.name,
        "client_id": client.client_id,
        "scopes": list(grant.scopes),
        "daily_credit_limit": grant.daily_credit_limit,
        "last_used_at": stamp(grant.last_used_at),
        "expires_at": stamp(grant.expires_at),
        "revoked_at": stamp(grant.revoked_at),
        "revoke_reason": grant.revoke_reason,
        "created_at": grant.created_at.isoformat(),
    }


def api_key_record(key: ApiKey) -> dict[str, Any]:
    return {
        "id": str(key.id),
        "name": key.name,
        "prefix": key.prefix,
        "scopes": list(key.scopes),
        "daily_credit_limit": key.daily_credit_limit,
        "last_used_at": stamp(key.last_used_at),
        "expires_at": stamp(key.expires_at),
        "revoked_at": stamp(key.revoked_at),
        "created_at": key.created_at.isoformat(),
    }


async def export_user_integrations(session: AsyncSession, user_id: UUID) -> object:
    store = SqlIntegrationsRepository(session)
    return {
        "grants": [grant_record(grant, client) for grant, client in await store.user_grants(user_id)],
        "api_keys": [api_key_record(key) for key in await store.user_api_keys(user_id)],
    }


async def purge_user_integrations(resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    await revoke_for_user(resources, session, user_id, RevokeReason.USER_DELETED.value)
    await SqlIntegrationsRepository(session).delete_user_data(user_id)


async def revoke_for_user(resources: Resources, session: AsyncSession, user_id: UUID, reason: str) -> None:
    cache = PrincipalCache(resources.redis_store, IntegrationsConfig.from_settings(resources.settings).deny_ttl)
    await revoke_user(cache, SqlIntegrationsRepository(session), user_id, reason, resources.clock.now())


async def settle_job_usage(session: AsyncSession, job_id: UUID, *, charged: int | None, released: bool) -> None:
    await SqlIntegrationsRepository(session).settle_usage(JOB_REFERENCE, job_id, charged=charged, released=released)


async def settle_publication_usage(
    session: AsyncSession, publication_id: UUID, *, charged: int, released: bool
) -> None:
    await SqlIntegrationsRepository(session).settle_usage(
        PUBLICATION_REFERENCE, publication_id, charged=charged, released=released
    )


async def revoke_for_deleted_user(event: UserDeletionRequested) -> None:
    resources = build_resources(get_settings(), application_name="motionile-integrations-deletion")
    try:
        async with resources.database.transaction() as session:
            await revoke_for_user(resources, session, event.user_id, RevokeReason.USER_DELETED.value)
    finally:
        await resources.aclose()


async def revoke_for_suspended_user(event: UserSuspended) -> None:
    resources = build_resources(get_settings(), application_name="motionile-integrations-suspension")
    try:
        async with resources.database.transaction() as session:
            await revoke_for_user(resources, session, event.user_id, RevokeReason.USER_SUSPENDED.value)
    finally:
        await resources.aclose()


async def revoke_after_sessions_revoked(event: SessionsRevokedEverywhere) -> None:
    resources = build_resources(get_settings(), application_name="motionile-integrations-sessions")
    try:
        await revoke_for_sessions_revoked(resources, event)
    finally:
        await resources.aclose()


async def revoke_for_sessions_revoked(resources: Resources, event: SessionsRevokedEverywhere) -> None:
    async with resources.database.transaction() as session:
        await revoke_for_user(resources, session, event.user_id, RevokeReason.USER.value)


def register_hooks() -> None:
    purge_registry.register(HOOK_NAME, purge_user_integrations)
    export_registry.register(HOOK_NAME, export_user_integrations)
    job_settlement_hooks.register(HOOK_NAME, settle_job_usage)
    publication_settlement_hooks.register(HOOK_NAME, settle_publication_usage)
    event_bus.subscribe(
        UserDeletionRequested, revoke_for_deleted_user, name=DELETION_SUBSCRIPTION_NAME, run_as_task=True
    )
    event_bus.subscribe(UserSuspended, revoke_for_suspended_user, name=SUSPENSION_SUBSCRIPTION_NAME, run_as_task=True)
    event_bus.subscribe(
        SessionsRevokedEverywhere,
        revoke_after_sessions_revoked,
        name=SESSIONS_SUBSCRIPTION_NAME,
        run_as_task=True,
    )
