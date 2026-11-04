from datetime import timedelta

import pytest
from tests.fakes.integrations import DEFAULT_LIMITS
from tests.unit.modules.integrations.support import USER, Harness, build_harness

from motionile.modules.integrations.exceptions import InvalidTokenError
from motionile.modules.integrations.schemas import ApiKeyCreateRequest


@pytest.fixture
def harness() -> Harness:
    built = build_harness()
    built.add_user()
    return built


async def new_key(harness: Harness, **fields: object) -> str:
    body = ApiKeyCreateRequest.model_validate({"name": "scripts", "scopes": ["videos:read"], **fields})
    return (await harness.service.create_api_key(USER, body)).key


async def test_access_tokens_authenticate_with_the_grant_principal(harness: Harness) -> None:
    client = harness.add_client()
    response = await harness.tokens(client)
    principal = await harness.service.authenticate_bearer(response.access_token)
    (grant,) = harness.world.grants.values()
    assert principal.user_id == USER
    assert principal.grant_id == grant.id
    assert principal.api_key_id is None
    assert principal.client_id == client.client_id
    assert principal.client_name == client.name
    assert principal.scopes == frozenset({"videos:read", "videos:create"})
    assert principal.daily_credit_limit == 300
    assert principal.principal_id == f"grant:{grant.id}"


@pytest.mark.parametrize("token", ["", "x" * 5000, "not.a.jwt", "mtl_short"])
async def test_malformed_bearers_are_invalid(harness: Harness, token: str) -> None:
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(token)


async def test_expired_access_tokens_are_invalid(harness: Harness) -> None:
    response = await harness.tokens(harness.add_client())
    harness.clock.advance(timedelta(seconds=3606))
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(response.access_token)


async def test_revoking_a_grant_denies_its_tokens_immediately_despite_the_cache(harness: Harness) -> None:
    response = await harness.tokens(harness.add_client())
    await harness.service.authenticate_bearer(response.access_token)
    (grant,) = harness.world.grants.values()
    await harness.service.revoke_grant(USER, grant.id)
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(response.access_token)


async def test_blocked_clients_and_inactive_users_fail_after_the_cache_expires(harness: Harness) -> None:
    client = harness.add_client()
    response = await harness.tokens(client)
    await harness.service.authenticate_bearer(response.access_token)
    harness.world.users[USER] = "suspended"
    (grant,) = harness.world.grants.values()
    await harness.deps.cache.forget_grant(grant.id)
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(response.access_token)
    harness.world.users[USER] = "active"
    client.blocked_at = harness.clock.now()
    client.block_reason = "abuse"
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(response.access_token)


async def test_last_used_is_updated_at_most_once_a_minute(harness: Harness) -> None:
    response = await harness.tokens(harness.add_client())
    (grant,) = harness.world.grants.values()
    grant.last_used_at = None
    await harness.service.authenticate_bearer(response.access_token)
    first = grant.last_used_at
    harness.clock.advance(timedelta(seconds=10))
    await harness.service.authenticate_bearer(response.access_token)
    assert first == grant.last_used_at
    assert first is not None


async def test_api_keys_authenticate_with_their_scopes_and_the_default_limit(harness: Harness) -> None:
    key = await new_key(harness)
    principal = await harness.service.authenticate_bearer(key)
    (stored,) = harness.world.keys.values()
    assert principal.api_key_id == stored.id
    assert principal.grant_id is None
    assert principal.scopes == frozenset({"videos:read"})
    assert principal.daily_credit_limit == DEFAULT_LIMITS.default_daily_credit_limit
    assert stored.last_used_at == harness.clock.now()
    assert principal.principal_id == f"api_key:{stored.id}"


async def test_revoked_expired_and_unknown_api_keys_are_invalid(harness: Harness) -> None:
    key = await new_key(harness, expiresAt=(harness.clock.now() + timedelta(days=1)).isoformat())
    await harness.service.authenticate_bearer(key)
    harness.clock.advance(timedelta(days=2))
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(key)
    live = await new_key(harness)
    await harness.service.authenticate_bearer(live)
    stored = next(item for item in harness.world.keys.values() if item.expires_at is None)
    await harness.service.revoke_api_key(USER, stored.id)
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(live)
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer("mtl_abcdefgh_" + "A" * 43)


async def test_api_keys_of_inactive_users_are_invalid(harness: Harness) -> None:
    key = await new_key(harness)
    harness.world.users[USER] = "deleted"
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(key)
