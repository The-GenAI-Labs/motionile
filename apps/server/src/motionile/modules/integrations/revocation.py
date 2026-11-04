from datetime import datetime
from uuid import UUID

from motionile.modules.integrations.cache import PrincipalCache
from motionile.modules.integrations.ports import IntegrationsStore


async def revoke_grant(
    cache: PrincipalCache, store: IntegrationsStore, grant_id: UUID, reason: str, now: datetime
) -> bool:
    await cache.deny_grant(grant_id)
    return await store.revoke_grant(grant_id, reason, now)


async def revoke_client(
    cache: PrincipalCache, store: IntegrationsStore, client_pk: UUID, reason: str, now: datetime
) -> list[UUID]:
    revoked = await store.revoke_client_grants(client_pk, reason, now)
    for grant_id in revoked:
        await cache.deny_grant(grant_id)
    return revoked


async def revoke_user(
    cache: PrincipalCache, store: IntegrationsStore, user_id: UUID, reason: str, now: datetime
) -> tuple[list[UUID], int]:
    grants = await store.revoke_user_grants(user_id, reason, now)
    for grant_id in grants:
        await cache.deny_grant(grant_id)
    digests = await store.revoke_user_api_keys(user_id, now)
    for digest in digests:
        await cache.deny_api_key(digest)
    return grants, len(digests)
