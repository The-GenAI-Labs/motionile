from datetime import timedelta
from uuid import UUID

import pytest
from tests.fakes.integrations import DEFAULT_LIMITS
from tests.unit.modules.integrations.support import (
    FAMILY,
    OTHER_USER,
    POST_METHOD,
    PUBLIC_METHOD,
    USER,
    Harness,
    build_harness,
)

from motionile.core.errors import UnauthorizedError
from motionile.core.security.reauthentication import ReauthenticationRequiredError
from motionile.modules.integrations.exceptions import (
    ApiKeyExpiryInvalidError,
    ApiKeyLimitReachedError,
    ApiKeyNotFoundError,
    ClientStateConflictError,
    DailyCreditLimitTooHighError,
    GrantNotFoundError,
    InvalidTokenError,
    RedirectUriInvalidError,
)
from motionile.modules.integrations.schemas import (
    AdminClientQuery,
    ApiKeyCreateRequest,
    ClientBlockRequest,
    GrantUpdateRequest,
    ManualClientCreateRequest,
)

ADMIN = UUID("0199eb00-0000-7000-8000-0000000000ff")


@pytest.fixture
def harness() -> Harness:
    built = build_harness()
    built.add_user()
    built.add_user(OTHER_USER)
    return built


def key_request(**fields: object) -> ApiKeyCreateRequest:
    return ApiKeyCreateRequest.model_validate({"name": "scripts", "scopes": ["videos:read"], **fields})


async def test_grants_are_listed_updated_and_revoked_by_their_owner_only(harness: Harness) -> None:
    client = harness.add_client(client_id="https://client.example/meta.json", registration_type="metadata_document")
    client.metadata_fetched_at = harness.clock.now()
    client.metadata_expires_at = harness.clock.now() + timedelta(hours=1)
    await harness.tokens(client)
    page = await harness.service.grants(USER, None, 20)
    (view,) = page.items
    assert view.client_host == "client.example"
    assert view.scopes == ["videos:read", "videos:create"]
    assert (await harness.service.grants(OTHER_USER, None, 20)).items == []
    with pytest.raises(GrantNotFoundError):
        await harness.service.update_grant(OTHER_USER, view.id, GrantUpdateRequest(daily_credit_limit=1))
    with pytest.raises(DailyCreditLimitTooHighError):
        await harness.service.update_grant(
            USER, view.id, GrantUpdateRequest(daily_credit_limit=DEFAULT_LIMITS.max_daily_credit_limit + 1)
        )
    updated = await harness.service.update_grant(USER, view.id, GrantUpdateRequest(daily_credit_limit=7))
    assert updated.daily_credit_limit == 7
    with pytest.raises(GrantNotFoundError):
        await harness.service.revoke_grant(OTHER_USER, view.id)
    await harness.service.revoke_grant(USER, view.id)
    assert (await harness.service.grants(USER, None, 20)).items == []
    with pytest.raises(GrantNotFoundError):
        await harness.service.revoke_grant(USER, view.id)
    assert harness.world.actions()[-2:] == ["integrations.grant.updated", "integrations.grant.revoked"]


async def test_updating_a_limit_refreshes_the_cached_principal(harness: Harness) -> None:
    response = await harness.tokens(harness.add_client())
    principal = await harness.service.authenticate_bearer(response.access_token)
    assert principal.grant_id is not None
    await harness.service.update_grant(USER, principal.grant_id, GrantUpdateRequest(daily_credit_limit=9))
    assert (await harness.service.authenticate_bearer(response.access_token)).daily_credit_limit == 9


async def test_grant_pages_use_cursors(harness: Harness) -> None:
    for index in range(3):
        harness.clock.advance(timedelta(seconds=1))
        await harness.tokens(harness.add_client(client_id=f"client-{index}"))
    first = await harness.service.grants(USER, None, 2)
    assert len(first.items) == 2
    assert first.next_cursor is not None
    second = await harness.service.grants(USER, first.next_cursor, 2)
    assert len(second.items) == 1
    assert second.next_cursor is None


async def test_api_keys_are_created_once_listed_without_secrets_and_revoked(harness: Harness) -> None:
    created = await harness.create_api_key(USER, key_request(scopes=["videos:read", "catalog:read"]))
    assert created.key.startswith(created.api_key.prefix)
    assert created.api_key.scopes == ["catalog:read", "videos:read"]
    (stored,) = harness.world.keys.values()
    assert created.key.encode() not in (stored.key_hash, stored.prefix.encode())
    page = await harness.service.api_keys(USER, None, 20)
    assert page.items[0].model_dump().get("key") is None
    with pytest.raises(ApiKeyNotFoundError):
        await harness.service.revoke_api_key(OTHER_USER, stored.id)
    await harness.service.revoke_api_key(USER, stored.id)
    assert (await harness.service.api_keys(USER, None, 20)).items == []
    assert "integrations.api_key.created" in harness.world.actions()
    assert all(created.key not in str(event.metadata) for event in harness.world.audit)


async def test_api_key_creation_needs_a_recent_proof_for_the_session_family(harness: Harness) -> None:
    with pytest.raises(ReauthenticationRequiredError) as raised:
        await harness.service.create_api_key(USER, key_request(), family_id=FAMILY)
    assert (raised.value.status_code, raised.value.code) == (403, "reauthentication_required")
    with pytest.raises(UnauthorizedError):
        await harness.service.create_api_key(USER, key_request(), family_id=None)
    await harness.prove(UUID("0199eb00-0000-7000-8000-0000000000f2"))
    with pytest.raises(ReauthenticationRequiredError):
        await harness.service.create_api_key(USER, key_request(), family_id=FAMILY)
    assert harness.world.keys == {}
    await harness.prove()
    created = await harness.service.create_api_key(USER, key_request(), family_id=FAMILY)
    assert created.api_key.id in harness.world.keys
    harness.clock.advance(timedelta(minutes=11))
    with pytest.raises(ReauthenticationRequiredError):
        await harness.service.create_api_key(USER, key_request(), family_id=FAMILY)


async def test_api_key_rules(harness: Harness) -> None:
    now = harness.clock.now()
    with pytest.raises(ApiKeyExpiryInvalidError):
        await harness.create_api_key(USER, key_request(expiresAt=(now - timedelta(minutes=1)).isoformat()))
    with pytest.raises(ApiKeyExpiryInvalidError):
        await harness.create_api_key(USER, key_request(expiresAt=(now + timedelta(days=400)).isoformat()))
    with pytest.raises(DailyCreditLimitTooHighError):
        await harness.create_api_key(USER, key_request(dailyCreditLimit=DEFAULT_LIMITS.max_daily_credit_limit + 1))
    for _ in range(DEFAULT_LIMITS.max_api_keys_per_user):
        await harness.create_api_key(USER, key_request())
    with pytest.raises(ApiKeyLimitReachedError):
        await harness.create_api_key(USER, key_request())
    harness.world.users[OTHER_USER] = "suspended"
    with pytest.raises(InvalidTokenError):
        await harness.create_api_key(OTHER_USER, key_request())


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "x", "scopes": []},
        {"name": "x", "scopes": ["videos:read", "videos:read"]},
        {"name": "x", "scopes": ["admin"]},
        {"name": "", "scopes": ["videos:read"]},
        {"name": "x" * 65, "scopes": ["videos:read"]},
        {"name": "x", "scopes": ["videos:read"], "dailyCreditLimit": -1},
        {"name": "x", "scopes": ["videos:read"], "expiresAt": "2027-01-01T00:00:00"},
        {"name": "x", "scopes": ["videos:read"], "extra": 1},
    ],
)
def test_api_key_requests_are_bounded(payload: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="validation error"):
        ApiKeyCreateRequest.model_validate(payload)


async def test_blocking_a_client_revokes_every_grant_and_is_audited(harness: Harness) -> None:
    client = harness.add_client()
    first = await harness.tokens(client)
    await harness.tokens(client, user_id=OTHER_USER)
    view = await harness.admin.block(ADMIN, client.id, ClientBlockRequest(reason="phishing"))
    assert view.blocked_at is not None
    assert view.live_grants == 0
    assert {grant.revoke_reason for grant in harness.world.grants.values()} == {"client_blocked"}
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(first.access_token)
    with pytest.raises(ClientStateConflictError):
        await harness.admin.block(ADMIN, client.id, ClientBlockRequest(reason="again"))
    blocked_event = next(event for event in harness.world.audit if event.action == "integrations.client.blocked")
    assert blocked_event.metadata == {"revokedGrants": 2}
    unblocked = await harness.admin.unblock(ADMIN, client.id)
    assert unblocked.blocked_at is None
    assert {grant.revoke_reason for grant in harness.world.grants.values()} == {"client_blocked"}


async def test_verify_and_search_clients(harness: Harness) -> None:
    client = harness.add_client(client_id="findme")
    harness.add_client(client_id="other")
    verified = await harness.admin.set_verified(ADMIN, client.id, verified=True)
    assert verified.verified is True
    with pytest.raises(ClientStateConflictError):
        await harness.admin.set_verified(ADMIN, client.id, verified=True)
    page = await harness.admin.clients(AdminClientQuery(query="findme"), None)
    assert [item.client_id for item in page.items] == ["findme"]
    page = await harness.admin.clients(AdminClientQuery(verified=False), None)
    assert [item.client_id for item in page.items] == ["other"]
    assert (await harness.admin.set_verified(ADMIN, client.id, verified=False)).verified is False


async def test_manual_clients_return_their_secret_once(harness: Harness) -> None:
    created = await harness.admin.create_manual(
        ADMIN,
        ManualClientCreateRequest(
            name="Partner",
            redirect_uris=["https://partner.example/cb"],
            token_endpoint_auth_method=POST_METHOD,
        ),
    )
    assert created.client_secret is not None
    stored = harness.world.clients[created.client.id]
    assert stored.registration_type == "manual"
    assert stored.created_by == ADMIN
    assert stored.client_secret_hash is not None
    public = await harness.admin.create_manual(
        ADMIN,
        ManualClientCreateRequest(
            name="Native", redirect_uris=["http://127.0.0.1/cb"], token_endpoint_auth_method=PUBLIC_METHOD
        ),
    )
    assert public.client_secret is None
    with pytest.raises(RedirectUriInvalidError):
        await harness.admin.create_manual(
            ADMIN, ManualClientCreateRequest(name="Bad", redirect_uris=["http://partner.example/cb"])
        )
