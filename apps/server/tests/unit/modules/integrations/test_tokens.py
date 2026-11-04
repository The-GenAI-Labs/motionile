from datetime import timedelta
from http import HTTPStatus
from uuid import UUID

import jwt
import pytest
from pydantic import SecretStr
from tests.unit.modules.integrations.support import (
    BASIC_METHOD,
    CLIENT_CREDENTIAL,
    ISSUER,
    RESOURCE,
    SIGNING_KEY,
    USER,
    VERIFIER,
    Harness,
    build_harness,
)

from motionile.core.config import AuthSettings
from motionile.core.errors import UnauthorizedError
from motionile.core.security.jwt import AccessTokens
from motionile.modules.integrations.exceptions import InvalidClientError, InvalidTokenError, OAuthProtocolError
from motionile.modules.integrations.oauth_schemas import BEARER
from motionile.modules.integrations.oauth_server import ClientCredentials


@pytest.fixture
def harness() -> Harness:
    built = build_harness()
    built.add_user()
    return built


async def exchange(harness: Harness, auth_code: str, credentials: ClientCredentials, **overrides: str | None) -> object:
    form = {
        "grant_type": "authorization_code",
        "code": auth_code,
        "redirect_uri": "https://client.example/callback",
        "code_verifier": VERIFIER,
        "resource": RESOURCE,
    }
    for name, value in overrides.items():
        if value is None:
            form.pop(name, None)
        else:
            form[name] = value
    return await harness.server.token(form, credentials)


async def oauth_error(harness: Harness, auth_code: str, credentials: ClientCredentials, **overrides: str | None) -> str:
    with pytest.raises(OAuthProtocolError) as raised:
        await exchange(harness, auth_code, credentials, **overrides)
    return raised.value.error


async def test_code_exchange_returns_bound_tokens(harness: Harness) -> None:
    client = harness.add_client()
    response = await harness.tokens(client)
    assert response.token_type == BEARER
    assert response.expires_in == 3600
    assert response.scope == "videos:read videos:create"
    header = jwt.get_unverified_header(response.access_token)
    assert header["typ"] == "at+jwt"
    claims = jwt.decode(
        response.access_token,
        SIGNING_KEY.public_key(),
        algorithms=["EdDSA"],
        audience=RESOURCE,
        options={"verify_exp": False, "verify_iat": False},
    )
    (grant,) = harness.world.grants.values()
    assert claims["iss"] == ISSUER
    assert claims["sub"] == str(USER)
    assert claims["client_id"] == client.client_id
    assert claims["gid"] == str(grant.id)
    assert claims["exp"] - claims["iat"] == 3600
    (refresh,) = harness.world.tokens.values()
    assert refresh.token_hash != response.refresh_token.encode()
    assert refresh.absolute_expires_at == grant.expires_at
    assert refresh.idle_expires_at == harness.clock.now() + timedelta(days=30)


@pytest.mark.parametrize(
    ("override", "error"),
    [
        ({"code_verifier": None}, "invalid_grant"),
        ({"code_verifier": "w" * 64}, "invalid_grant"),
        ({"redirect_uri": "https://client.example/other"}, "invalid_grant"),
        ({"redirect_uri": None}, "invalid_grant"),
        ({"resource": None}, "invalid_request"),
        ({"resource": "https://mcp.motionile.test/elsewhere"}, "invalid_target"),
        ({"code": None}, "invalid_request"),
    ],
)
async def test_code_exchange_checks_pkce_redirect_and_resource(
    harness: Harness, override: dict[str, str | None], error: str
) -> None:
    client = harness.add_client()
    code = await harness.code(client)
    assert await oauth_error(harness, code, harness.credentials(client), **override) == error


async def test_grant_type_validation(harness: Harness) -> None:
    client = harness.add_client()
    credentials = harness.credentials(client)
    for form, error in (
        ({}, "invalid_request"),
        ({"grant_type": "client_credentials"}, "unsupported_grant_type"),
        ({"grant_type": "implicit"}, "unsupported_grant_type"),
    ):
        with pytest.raises(OAuthProtocolError) as raised:
            await harness.server.token(form, credentials)
        assert raised.value.error == error
    client.grant_types = ["authorization_code"]
    with pytest.raises(OAuthProtocolError) as raised:
        await harness.server.token({"grant_type": "refresh_token", "refresh_token": "x"}, credentials)
    assert raised.value.error == "unauthorized_client"


async def test_codes_expire_after_sixty_seconds(harness: Harness) -> None:
    client = harness.add_client()
    code = await harness.code(client)
    await harness.redis.client.delete(harness.server.code_key(code))
    assert await oauth_error(harness, code, harness.credentials(client)) == "invalid_grant"


async def test_a_replayed_code_fails_and_revokes_the_grant_it_issued(harness: Harness) -> None:
    client = harness.add_client()
    code = await harness.code(client)
    await exchange(harness, code, harness.credentials(client))
    assert await oauth_error(harness, code, harness.credentials(client)) == "invalid_grant"
    (grant,) = harness.world.grants.values()
    assert grant.revoke_reason == "reuse_detected"
    assert all(token.revoked_at is not None for token in harness.world.tokens.values())
    assert await harness.deps.cache.grant_denied(grant.id)


async def test_codes_are_bound_to_their_client(harness: Harness) -> None:
    client = harness.add_client()
    other = harness.add_client(client_id="other-client")
    code = await harness.code(client)
    assert await oauth_error(harness, code, harness.credentials(other)) == "invalid_grant"


async def test_public_and_confidential_client_authentication(harness: Harness) -> None:
    public = harness.add_client()
    confidential = harness.add_client(client_id="secret-client", method=BASIC_METHOD, secret=CLIENT_CREDENTIAL)
    with pytest.raises(InvalidClientError) as raised:
        await exchange(harness, await harness.code(public), ClientCredentials(public.client_id, "unexpected", "post"))
    assert raised.value.status == HTTPStatus.UNAUTHORIZED
    assert raised.value.headers["WWW-Authenticate"].startswith("Basic")
    with pytest.raises(InvalidClientError):
        await exchange(harness, await harness.code(confidential), harness.credentials(confidential))
    with pytest.raises(InvalidClientError):
        await exchange(
            harness, await harness.code(confidential), ClientCredentials(confidential.client_id, "wrong", "basic")
        )
    with pytest.raises(InvalidClientError):
        await exchange(harness, "code", ClientCredentials(None, None, "none"))
    with pytest.raises(InvalidClientError):
        await exchange(harness, "code", ClientCredentials("unknown", None, "none"))
    code = await harness.code(confidential)
    response = await exchange(harness, code, ClientCredentials(confidential.client_id, CLIENT_CREDENTIAL, "basic"))
    assert response is not None


async def test_blocked_clients_cannot_use_the_token_endpoint(harness: Harness) -> None:
    client = harness.add_client()
    code = await harness.code(client)
    client.blocked_at = harness.clock.now()
    client.block_reason = "abuse"
    with pytest.raises(InvalidClientError):
        await exchange(harness, code, harness.credentials(client))


async def test_refresh_rotates_and_preserves_the_grant(harness: Harness) -> None:
    client = harness.add_client()
    first = await harness.tokens(client)
    harness.clock.advance(timedelta(minutes=5))
    second = await harness.refresh(client, first.refresh_token)
    assert second.refresh_token != first.refresh_token
    assert second.access_token != first.access_token
    old, new = sorted(harness.world.tokens.values(), key=lambda token: token.created_at)
    assert old.rotated_at == harness.clock.now()
    assert new.parent_id == old.id
    assert new.absolute_expires_at == old.absolute_expires_at
    narrowed = await harness.refresh(client, second.refresh_token, scope="videos:read")
    assert narrowed.scope == "videos:read"


async def test_refresh_reuse_within_grace_is_rejected_without_revocation(harness: Harness) -> None:
    client = harness.add_client()
    first = await harness.tokens(client)
    await harness.refresh(client, first.refresh_token)
    harness.clock.advance(timedelta(seconds=5))
    with pytest.raises(OAuthProtocolError) as raised:
        await harness.refresh(client, first.refresh_token)
    assert raised.value.error == "invalid_grant"
    (grant,) = harness.world.grants.values()
    assert grant.revoked_at is None


async def test_refresh_reuse_after_grace_revokes_the_grant(harness: Harness) -> None:
    client = harness.add_client()
    first = await harness.tokens(client)
    second = await harness.refresh(client, first.refresh_token)
    harness.clock.advance(timedelta(seconds=11))
    with pytest.raises(OAuthProtocolError):
        await harness.refresh(client, first.refresh_token)
    (grant,) = harness.world.grants.values()
    assert grant.revoke_reason == "reuse_detected"
    with pytest.raises(OAuthProtocolError) as raised:
        await harness.refresh(client, second.refresh_token)
    assert raised.value.error == "invalid_grant"
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(second.access_token)
    assert "integrations.refresh.reused" in harness.world.actions()


@pytest.mark.parametrize(
    ("extra", "error"),
    [
        ({"scope": "publishing:write"}, "invalid_scope"),
        ({"scope": "nonsense"}, "invalid_scope"),
        ({"resource": "https://elsewhere.example/mcp"}, "invalid_target"),
    ],
)
async def test_refresh_validates_scope_and_resource(harness: Harness, extra: dict[str, str], error: str) -> None:
    client = harness.add_client()
    first = await harness.tokens(client)
    with pytest.raises(OAuthProtocolError) as raised:
        await harness.refresh(client, first.refresh_token, **extra)
    assert raised.value.error == error


async def test_refresh_tokens_expire_when_idle_and_with_the_grant(harness: Harness) -> None:
    client = harness.add_client()
    first = await harness.tokens(client)
    harness.clock.advance(timedelta(days=31))
    with pytest.raises(OAuthProtocolError) as raised:
        await harness.refresh(client, first.refresh_token)
    assert raised.value.error == "invalid_grant"


async def test_refresh_tokens_are_bound_to_their_client(harness: Harness) -> None:
    client = harness.add_client()
    other = harness.add_client(client_id="other-client")
    first = await harness.tokens(client)
    with pytest.raises(OAuthProtocolError):
        await harness.refresh(other, first.refresh_token)
    (grant,) = harness.world.grants.values()
    assert grant.revoked_at is None


async def test_suspended_users_cannot_refresh(harness: Harness) -> None:
    client = harness.add_client()
    first = await harness.tokens(client)
    harness.world.users[USER] = "suspended"
    with pytest.raises(OAuthProtocolError):
        await harness.refresh(client, first.refresh_token)


async def test_api_tokens_and_mcp_tokens_are_not_interchangeable(harness: Harness) -> None:
    client = harness.add_client()
    mcp_token = (await harness.tokens(client)).access_token
    seed = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
    settings = AuthSettings(jwt_keys={"k1": SecretStr(seed)}, jwt_current_kid="k1", jwt_issuer=ISSUER)
    api = AccessTokens(settings, harness.clock, harness.redis)
    with pytest.raises(UnauthorizedError) as raised:
        api.decode(mcp_token)
    assert raised.value.code == "unauthenticated"
    api_token = api.issue(USER, UUID(int=7), ["user"])
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(api_token)


async def test_tokens_from_another_issuer_or_audience_are_rejected(harness: Harness) -> None:
    payload = {
        "iss": ISSUER,
        "sub": str(USER),
        "aud": "https://other.example/mcp",
        "client_id": "c",
        "scope": "videos:read",
        "gid": str(UUID(int=1)),
        "iat": int(harness.clock.now().timestamp()),
        "exp": int(harness.clock.now().timestamp()) + 60,
        "jti": str(UUID(int=2)),
    }
    for changes in ({}, {"aud": RESOURCE, "iss": "https://evil.example"}):
        token = jwt.encode(
            {**payload, **changes}, SIGNING_KEY, algorithm="EdDSA", headers={"kid": "k1", "typ": "at+jwt"}
        )
        with pytest.raises(InvalidTokenError):
            harness.deps.tokens.decode(token)
    plain = jwt.encode(
        {**payload, "aud": RESOURCE}, SIGNING_KEY, algorithm="EdDSA", headers={"kid": "k1", "typ": "JWT"}
    )
    with pytest.raises(InvalidTokenError):
        harness.deps.tokens.decode(plain)


async def test_revoking_a_refresh_token_revokes_the_grant(harness: Harness) -> None:
    client = harness.add_client()
    response = await harness.tokens(client)
    await harness.server.revoke({"token": response.refresh_token}, harness.credentials(client))
    (grant,) = harness.world.grants.values()
    assert grant.revoke_reason == "client"
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(response.access_token)


async def test_revoking_an_access_token_denies_only_that_token(harness: Harness) -> None:
    client = harness.add_client()
    response = await harness.tokens(client)
    await harness.server.revoke({"token": response.access_token}, harness.credentials(client))
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(response.access_token)
    (grant,) = harness.world.grants.values()
    assert grant.revoked_at is None
    renewed = await harness.refresh(client, response.refresh_token)
    assert (await harness.service.authenticate_bearer(renewed.access_token)).grant_id == grant.id


async def test_revocation_ignores_unknown_and_foreign_tokens(harness: Harness) -> None:
    client = harness.add_client()
    other = harness.add_client(client_id="other-client")
    response = await harness.tokens(client)
    await harness.server.revoke({"token": "unknown"}, harness.credentials(client))
    await harness.server.revoke({"token": "a.b.c"}, harness.credentials(client))
    await harness.server.revoke({"token": response.refresh_token}, harness.credentials(other))
    await harness.server.revoke({"token": response.access_token}, harness.credentials(other))
    assert await harness.service.authenticate_bearer(response.access_token)
    with pytest.raises(OAuthProtocolError) as raised:
        await harness.server.revoke({}, harness.credentials(client))
    assert raised.value.error == "invalid_request"
    with pytest.raises(InvalidClientError):
        await harness.server.revoke({"token": "x"}, ClientCredentials("nobody", None, "none"))
