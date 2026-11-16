from dataclasses import replace
from datetime import timedelta

import orjson
import pytest
from tests.fakes.integrations import DEFAULT_LIMITS
from tests.unit.modules.integrations.support import (
    CONSENT,
    FAMILY,
    ISSUER,
    OTHER_USER,
    PUBLIC_METHOD,
    REDIRECT,
    USER,
    VERIFIED_CIMD,
    VERIFIER,
    Harness,
    build_harness,
    query_of,
)

from motionile.core.security.reauthentication import ReauthenticationRequiredError
from motionile.modules.integrations.client_metadata import FetchedDocument
from motionile.modules.integrations.exceptions import (
    ClientBlockedError,
    ConsentRequestNotFoundError,
    DailyCreditLimitTooHighError,
    GrantLimitReachedError,
    ScopeNotRequestedError,
)
from motionile.modules.integrations.oauth_server import AuthorizationQuery
from motionile.modules.integrations.pkce import s256_challenge
from motionile.modules.integrations.schemas import ConsentApproveRequest


@pytest.fixture
def harness() -> Harness:
    built = build_harness()
    built.add_user()
    return built


def approval(scopes: list[str], limit: int = 100) -> ConsentApproveRequest:
    return ConsentApproveRequest.model_validate({"scopes": scopes, "dailyCreditLimit": limit})


async def test_metadata_lists_the_required_fields(harness: Harness) -> None:
    metadata = harness.server.metadata()
    assert metadata.issuer == ISSUER
    assert metadata.authorization_endpoint == f"{ISSUER}/v1/oauth/authorize"
    assert metadata.code_challenge_methods_supported == ["S256"]
    assert metadata.client_id_metadata_document_supported is True
    assert metadata.authorization_response_iss_parameter_supported is True
    assert "none" in metadata.token_endpoint_auth_methods_supported
    assert "private_key_jwt" in metadata.token_endpoint_auth_methods_supported
    assert metadata.token_endpoint_auth_signing_alg_values_supported == ["ES256", "RS256", "EdDSA"]
    assert "offline_access" in metadata.scopes_supported
    assert metadata.response_types_supported == ["code"]


async def test_authorize_stores_the_request_and_sends_the_browser_to_consent(harness: Harness) -> None:
    client = harness.add_client()
    request_id = await harness.request_id(client)
    view = await harness.server.consent(USER, request_id)
    assert view.client.redirect_host == "client.example"
    assert view.client.verified is False
    assert [scope.scope for scope in view.scopes] == ["videos:read", "videos:create"]
    assert {scope.scope: scope.preselected for scope in view.scopes} == {"videos:read": True, "videos:create": False}
    assert view.daily_credit_limit.default == DEFAULT_LIMITS.default_daily_credit_limit
    assert view.existing_grant is None


@pytest.mark.parametrize(
    ("override", "error"),
    [
        ({"client_id": None}, "invalid_client"),
        ({"client_id": "unknown"}, "invalid_client"),
        ({"redirect_uri": None}, "invalid_redirect_uri"),
        ({"redirect_uri": "https://evil.example/callback"}, "invalid_redirect_uri"),
        ({"redirect_uri": f"{REDIRECT}/"}, "invalid_redirect_uri"),
    ],
)
async def test_unredirectable_errors_render_the_web_error_page(
    harness: Harness, override: dict[str, str | None], error: str
) -> None:
    client = harness.add_client()
    location = await harness.server.authorize(harness.query(client, **override))
    assert location == f"{CONSENT}?error={error}"


@pytest.mark.parametrize(
    ("override", "error"),
    [
        ({"response_type": "token"}, "unsupported_response_type"),
        ({"response_type": "code id_token"}, "unsupported_response_type"),
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"code_challenge_method": None}, "invalid_request"),
        ({"code_challenge": None}, "invalid_request"),
        ({"code_challenge": "short"}, "invalid_request"),
        ({"resource": None}, "invalid_target"),
        ({"resource": "https://mcp.motionile.test/other"}, "invalid_target"),
        ({"resource": "https://api.motionile.test"}, "invalid_target"),
        ({"scope": "videos:read admin:all"}, "invalid_scope"),
        ({"state": "s" * 1025}, "invalid_request"),
    ],
)
async def test_redirectable_errors_return_error_state_and_issuer(
    harness: Harness, override: dict[str, str | None], error: str
) -> None:
    client = harness.add_client()
    location = await harness.server.authorize(harness.query(client, **override))
    assert location.startswith(f"{REDIRECT}?")
    query = query_of(location)
    assert query["error"] == error
    assert query["iss"] == ISSUER
    assert query.get("state") == ("state-123" if "state" not in override else None)


async def test_canonical_resource_variants_are_accepted(harness: Harness) -> None:
    client = harness.add_client()
    location = await harness.server.authorize(harness.query(client, resource="HTTPS://MCP.motionile.test:443/mcp/"))
    assert location.startswith(f"{CONSENT}?request=")


async def test_repeated_parameters_are_rejected(harness: Harness) -> None:
    client = harness.add_client()
    base = harness.query(client)
    redirectable = replace(base, duplicated=frozenset({"scope"}))
    assert query_of(await harness.server.authorize(redirectable))["error"] == "invalid_request"
    unsafe = replace(base, duplicated=frozenset({"redirect_uri"}))
    assert await harness.server.authorize(unsafe) == f"{CONSENT}?error=invalid_request"


async def test_blocked_clients_are_refused(harness: Harness) -> None:
    client = harness.add_client()
    client.blocked_at = harness.clock.now()
    client.block_reason = "abuse"
    assert query_of(await harness.server.authorize(harness.query(client)))["error"] == "access_denied"


async def test_empty_scope_requests_the_default_set(harness: Harness) -> None:
    client = harness.add_client()
    request_id = await harness.request_id(client, scope=None)
    view = await harness.server.consent(USER, request_id)
    assert [scope.scope for scope in view.scopes] == ["catalog:read", "skills:read", "videos:read", "credits:read"]


async def test_loopback_redirects_match_any_port(harness: Harness) -> None:
    client = harness.add_client(redirect_uris=("http://localhost/callback",))
    request_id = await harness.request_id(client, redirect_uri="http://localhost:43123/callback")
    view = await harness.server.consent(USER, request_id)
    assert view.client.localhost_only is True
    assert view.client.redirect_uri == "http://localhost:43123/callback"


async def test_approve_issues_a_code_with_state_and_issuer_and_stores_only_approved_scopes(harness: Harness) -> None:
    client = harness.add_client()
    request_id = await harness.request_id(client)
    approved = await harness.approve(USER, request_id, approval(["videos:read"], 250))
    query = query_of(approved.redirect_url)
    assert approved.redirect_url.startswith(f"{REDIRECT}?")
    assert query["state"] == "state-123"
    assert query["iss"] == ISSUER
    assert len(query["code"]) == 43
    (grant,) = harness.world.grants.values()
    assert grant.scopes == ["videos:read"]
    assert grant.daily_credit_limit == 250
    assert grant.expires_at == harness.clock.now() + timedelta(days=90)
    assert "integrations.grant.approved" in harness.world.actions()


async def test_consent_approval_needs_a_recent_proof_and_keeps_the_request(harness: Harness) -> None:
    client = harness.add_client()
    request_id = await harness.request_id(client)
    with pytest.raises(ReauthenticationRequiredError) as raised:
        await harness.server.approve(USER, request_id, approval(["videos:read"]), family_id=FAMILY)
    assert (raised.value.status_code, raised.value.code) == (403, "reauthentication_required")
    assert harness.world.grants == {}
    await harness.prove()
    approved = await harness.server.approve(USER, request_id, approval(["videos:read"]), family_id=FAMILY)
    assert "code" in query_of(approved.redirect_url)


async def test_requests_are_single_use_and_bound_to_the_first_viewer(harness: Harness) -> None:
    harness.add_user(OTHER_USER)
    client = harness.add_client()
    request_id = await harness.request_id(client)
    await harness.server.consent(USER, request_id)
    with pytest.raises(ConsentRequestNotFoundError):
        await harness.server.consent(OTHER_USER, request_id)
    with pytest.raises(ConsentRequestNotFoundError):
        await harness.approve(OTHER_USER, request_id, approval(["videos:read"]))
    await harness.approve(USER, request_id, approval(["videos:read"]))
    with pytest.raises(ConsentRequestNotFoundError):
        await harness.approve(USER, request_id, approval(["videos:read"]))
    with pytest.raises(ConsentRequestNotFoundError):
        await harness.server.consent(USER, "not-a-request-id")


async def test_approval_validates_scopes_and_the_daily_limit(harness: Harness) -> None:
    client = harness.add_client()
    request_id = await harness.request_id(client)
    with pytest.raises(ScopeNotRequestedError):
        await harness.approve(USER, request_id, approval(["publishing:write"]))
    with pytest.raises(DailyCreditLimitTooHighError):
        await harness.approve(USER, request_id, approval(["videos:read"], DEFAULT_LIMITS.max_daily_credit_limit + 1))
    assert not harness.world.grants
    await harness.approve(USER, request_id, approval(["videos:read"]))


async def test_approval_of_a_blocked_client_fails(harness: Harness) -> None:
    client = harness.add_client()
    request_id = await harness.request_id(client)
    client.blocked_at = harness.clock.now()
    client.block_reason = "abuse"
    with pytest.raises(ClientBlockedError):
        await harness.approve(USER, request_id, approval(["videos:read"]))


async def test_reconsent_updates_the_live_grant_and_revokes_its_refresh_tokens(harness: Harness) -> None:
    client = harness.add_client()
    first = await harness.tokens(client)
    (grant,) = harness.world.grants.values()
    request_id = await harness.request_id(client)
    view = await harness.server.consent(USER, request_id)
    assert view.existing_grant is not None
    assert view.existing_grant.id == grant.id
    await harness.approve(USER, request_id, approval(["videos:create"], 42))
    assert list(harness.world.grants) == [grant.id]
    assert grant.scopes == ["videos:create"]
    assert grant.daily_credit_limit == 42
    assert all(token.revoked_at is not None for token in harness.world.tokens.values())
    assert first.refresh_token


async def test_the_number_of_connected_clients_is_capped(harness: Harness) -> None:
    for index in range(DEFAULT_LIMITS.max_clients_per_user):
        client = harness.add_client(client_id=f"client-{index}")
        await harness.code(client)
    extra = harness.add_client(client_id="one-too-many")
    request_id = await harness.request_id(extra)
    with pytest.raises(GrantLimitReachedError):
        await harness.approve(USER, request_id, approval(["videos:read"]))
    await harness.server.consent(USER, request_id)


async def test_deny_redirects_with_access_denied(harness: Harness) -> None:
    client = harness.add_client()
    request_id = await harness.request_id(client)
    denied = await harness.server.deny(USER, request_id)
    query = query_of(denied.redirect_url)
    assert query == {"error": "access_denied", "state": "state-123", "iss": ISSUER}
    assert not harness.world.grants
    with pytest.raises(ConsentRequestNotFoundError):
        await harness.server.deny(USER, request_id)


def document(url: str, /, **fields: object) -> FetchedDocument:
    body = {
        "client_id": url,
        "client_name": "Claude",
        "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
        "grant_types": ["authorization_code", "refresh_token", "urn:ietf:params:oauth:grant-type:jwt-bearer"],
        "token_endpoint_auth_method": "none",
        **fields,
    }
    return FetchedDocument(body=orjson.dumps(body), cache_control="max-age=3600")


async def test_metadata_document_clients_are_fetched_cached_and_verified(harness: Harness) -> None:
    harness.fetcher.documents[VERIFIED_CIMD] = document(VERIFIED_CIMD)
    query = AuthorizationQuery(
        client_id=VERIFIED_CIMD,
        redirect_uri="https://claude.ai/api/mcp/auth_callback",
        response_type="code",
        code_challenge=s256_challenge(VERIFIER),
        code_challenge_method="S256",
        resource="https://mcp.motionile.test/mcp",
        scope=None,
        state=None,
    )
    first = await harness.server.authorize(query)
    second = await harness.server.authorize(query)
    assert first.startswith(f"{CONSENT}?request=")
    assert second.startswith(f"{CONSENT}?request=")
    assert harness.fetcher.calls == [VERIFIED_CIMD]
    (client,) = harness.world.clients.values()
    assert client.registration_type == "metadata_document"
    assert client.is_verified is True
    assert client.grant_types == ["authorization_code", "refresh_token"]
    assert client.metadata_expires_at == harness.clock.now() + timedelta(hours=1)
    view = await harness.server.consent(USER, query_of(first)["request"])
    assert view.client.client_host == "claude.ai"
    harness.clock.advance(timedelta(hours=2))
    await harness.server.authorize(query)
    assert harness.fetcher.calls == [VERIFIED_CIMD, VERIFIED_CIMD]


@pytest.mark.parametrize(
    "fields",
    [
        {"client_id": "https://other.example/client.json"},
        {"client_name": None},
        {"redirect_uris": []},
        {"redirect_uris": ["http://evil.example/cb"]},
        {"token_endpoint_auth_method": "private_key_jwt"},
        {"grant_types": ["client_credentials"]},
    ],
)
async def test_invalid_metadata_documents_are_refused(harness: Harness, fields: dict[str, object]) -> None:
    url = "https://client.example/oauth/client.json"
    harness.fetcher.documents[url] = document(url, **fields)
    location = await harness.server.authorize(
        AuthorizationQuery(client_id=url, redirect_uri="https://claude.ai/api/mcp/auth_callback")
    )
    assert location == f"{CONSENT}?error=invalid_client"
    assert not harness.world.clients


async def test_chatgpt_style_document_with_private_key_jwt_and_none_supported_is_public(harness: Harness) -> None:
    url = "https://chatgpt.com/oauth/client.json"
    harness.fetcher.documents[url] = document(
        url,
        **{
            "redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
            "token_endpoint_auth_method": "private_key_jwt",
            "token_endpoint_auth_methods_supported": [PUBLIC_METHOD, "private_key_jwt"],
        },
    )
    client = await harness.server.resolve_client(url)
    assert client is not None
    assert client.token_endpoint_auth_method == PUBLIC_METHOD
    assert client.client_secret_hash is None


async def test_unreachable_metadata_documents_are_refused(harness: Harness) -> None:
    location = await harness.server.authorize(
        AuthorizationQuery(client_id="https://unreachable.example/client.json", redirect_uri=REDIRECT)
    )
    assert location == f"{CONSENT}?error=invalid_client"
