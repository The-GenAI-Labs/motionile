from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.security.tokens import token_hash
from motionile.modules.integrations import ApiKey, McpClient, McpGrant, McpRefreshToken
from motionile.modules.integrations.client_metadata import PUBLIC_CLIENT
from motionile.modules.integrations.ports import ClientFilter, UsageReservation
from motionile.modules.integrations.repository import SqlIntegrationsRepository
from motionile.modules.integrations.tasks import retention_cutoffs

NOW = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)


async def make_user(session: AsyncSession, status: str = "active") -> UUID:
    user_id = new_id()
    await session.execute(
        text("INSERT INTO users (id, name, status) VALUES (:id, 'Test', :status)"), {"id": user_id, "status": status}
    )
    return user_id


async def make_client(store: SqlIntegrationsRepository, client_id: str = "dyn", **fields: object) -> McpClient:
    client = McpClient(
        id=new_id(),
        client_id=client_id,
        registration_type=fields.pop("registration_type", "dynamic"),
        name="Client",
        redirect_uris=["https://client.example/cb"],
        grant_types=["authorization_code", "refresh_token"],
        token_endpoint_auth_method=PUBLIC_CLIENT,
        metadata_={},
        created_at=NOW,
        updated_at=NOW,
        **fields,
    )
    await store.add_client(client)
    return client


async def make_grant(store: SqlIntegrationsRepository, user_id: UUID, client: McpClient, **fields: object) -> McpGrant:
    grant = McpGrant(
        id=new_id(),
        user_id=user_id,
        client_id=client.id,
        scopes=["videos:read", "videos:create"],
        resource="https://mcp.motionile.test/mcp",
        daily_credit_limit=100,
        expires_at=fields.pop("expires_at", NOW + timedelta(days=90)),
        created_at=NOW,
        updated_at=NOW,
        **fields,
    )
    await store.add_grant(grant)
    return grant


def reservation(user_id: UUID, grant: McpGrant, reference: UUID, amount: int, at: datetime) -> UsageReservation:
    return UsageReservation(
        user_id=user_id,
        grant_id=grant.id,
        api_key_id=None,
        tool="create_video",
        reference_type="job",
        reference_id=reference,
        credits=amount,
        now=at,
    )


async def test_grant_lookups_are_owner_scoped_and_revocation_cascades_to_tokens(
    rolled_back_session: AsyncSession,
) -> None:
    store = SqlIntegrationsRepository(rolled_back_session)
    owner = await make_user(rolled_back_session)
    stranger = await make_user(rolled_back_session)
    client = await make_client(store)
    grant = await make_grant(store, owner, client)
    token = McpRefreshToken(
        id=new_id(),
        grant_id=grant.id,
        token_hash=token_hash("refresh"),
        idle_expires_at=NOW + timedelta(days=30),
        absolute_expires_at=grant.expires_at,
        created_at=NOW,
        updated_at=NOW,
    )
    await store.add_refresh_token(token)
    assert await store.owned_grant(stranger, grant.id) is None
    assert (await store.owned_grant(owner, grant.id, lock=True)) is grant
    record = await store.grant_record(grant.id)
    assert record is not None
    assert record.user_status == "active"
    assert await store.live_grant_count(owner, NOW) == 1
    assert await store.revoke_grant(grant.id, "user", NOW)
    assert not await store.revoke_grant(grant.id, "user", NOW)
    refreshed = await store.refresh_token(token_hash("refresh"), lock=True)
    assert refreshed is not None
    assert refreshed.revoked_at is not None
    assert await store.live_grant(owner, client.id) is None


async def test_client_page_filters_and_counts_live_grants(rolled_back_session: AsyncSession) -> None:
    store = SqlIntegrationsRepository(rolled_back_session)
    user = await make_user(rolled_back_session)
    claude = await make_client(
        store, "https://claude.ai/oauth/mcp-oauth-client-metadata", registration_type="metadata_document"
    )
    other = await make_client(store, "other_100%")
    await make_grant(store, user, claude)
    rows = await store.client_page(ClientFilter(query="claude"), None, 10)
    assert [(row.client.id, row.live_grants) for row in rows] == [(claude.id, 1)]
    escaped = await store.client_page(ClientFilter(query="100%"), None, 10)
    assert [row.client.id for row in escaped] == [other.id]
    assert [row.client.id for row in await store.client_page(ClientFilter(registration_type="dynamic"), None, 10)] == [
        other.id
    ]


async def test_spend_accounting_counts_reserved_and_committed_in_the_window(rolled_back_session: AsyncSession) -> None:
    store = SqlIntegrationsRepository(rolled_back_session)
    user = await make_user(rolled_back_session)
    grant = await make_grant(store, user, await make_client(store))
    first, second, old = new_id(), new_id(), new_id()
    await store.reserve_usage(reservation(user, grant, first, 40, NOW))
    await store.reserve_usage(reservation(user, grant, second, 30, NOW))
    await store.reserve_usage(reservation(user, grant, old, 500, NOW - timedelta(hours=25)))
    since = NOW - timedelta(hours=24)
    assert await store.spent_since(grant_id=grant.id, api_key_id=None, since=since, exclude=None) == 70
    assert await store.settle_usage("job", first, charged=100, released=False)
    assert not await store.settle_usage("job", first, charged=1, released=True)
    assert await store.settle_usage("job", second, charged=None, released=True)
    assert await store.spent_since(grant_id=grant.id, api_key_id=None, since=since, exclude=None) == 40
    await store.reserve_usage(reservation(user, grant, second, 10, NOW))
    assert await store.spent_since(grant_id=grant.id, api_key_id=None, since=since, exclude=("job", first)) == 10
    await store.reserve_usage(reservation(user, grant, first, 1, NOW))
    assert await store.spent_since(grant_id=grant.id, api_key_id=None, since=since, exclude=None) == 50


async def test_api_keys_are_found_by_hash_and_revoked_per_user(rolled_back_session: AsyncSession) -> None:
    store = SqlIntegrationsRepository(rolled_back_session)
    user = await make_user(rolled_back_session)
    digest = token_hash("mtl_abcdefgh_" + "a" * 43)
    key = ApiKey(
        id=new_id(),
        user_id=user,
        name="ci",
        prefix="mtl_abcdefgh",
        key_hash=digest,
        scopes=["videos:read"],
        created_at=NOW,
        updated_at=NOW,
    )
    await store.add_api_key(key)
    record = await store.api_key_record(digest)
    assert record is not None
    assert record.key.id == key.id
    assert await store.live_api_key_count(user, NOW) == 1
    assert await store.revoke_user_api_keys(user, NOW) == [digest]
    assert await store.live_api_key_count(user, NOW) == 0


async def test_retention_purges_only_expired_rows(rolled_back_session: AsyncSession) -> None:
    store = SqlIntegrationsRepository(rolled_back_session)
    user = await make_user(rolled_back_session)
    now = NOW + timedelta(days=400)
    used = await make_client(store, "used")
    unused = await make_client(store, "unused")
    document = await make_client(store, "https://a.example/client.json", registration_type="metadata_document")
    stale = await make_grant(store, user, used, revoked_at=NOW, revoke_reason="user")
    live = await make_grant(store, user, used, expires_at=now + timedelta(days=1))
    result = await store.purge(retention_cutoffs(now))
    assert result.grants == 1
    assert result.dynamic_clients == 1
    assert await store.grant(stale.id) is None
    assert await store.grant(live.id) is not None
    assert await store.client(unused.id) is None
    assert await store.client(document.id) is not None
    assert await store.client(used.id) is not None
