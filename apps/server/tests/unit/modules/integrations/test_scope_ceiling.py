from uuid import UUID

import pytest
from tests.unit.modules.integrations.support import (
    FAMILY,
    REDIRECT,
    USER,
    VERIFIER,
    Harness,
    build_harness,
    query_of,
)

from motionile.core.security.reauthentication import ReauthenticationRequiredError
from motionile.modules.integrations.exceptions import (
    ClientStateConflictError,
    InvalidTokenError,
    OAuthProtocolError,
    ScopeNotAllowedError,
)
from motionile.modules.integrations.models import McpClient
from motionile.modules.integrations.schemas import (
    ClientScopesRequest,
    ConsentApproveRequest,
    ManualClientCreateRequest,
)

ADMIN = UUID("0199eb00-0000-7000-8000-0000000000ff")
ADMIN_FAMILY = UUID("0199eb00-0000-7000-8000-0000000000fa")
WIDE = ("videos:read", "videos:create")


@pytest.fixture
def harness() -> Harness:
    built = build_harness()
    built.add_user()
    return built


def ceiling(*scopes: str, reason: str = "least privilege") -> ClientScopesRequest:
    return ClientScopesRequest.model_validate({"allowedScopes": list(scopes) or None, "reason": reason})


async def set_ceiling(harness: Harness, client: McpClient, *scopes: str) -> tuple[int, int]:
    await harness.prove(ADMIN_FAMILY)
    changed = await harness.admin.set_allowed_scopes(ADMIN, client.id, ceiling(*scopes), family_id=ADMIN_FAMILY)
    return changed.narrowed_grants, changed.revoked_grants


async def test_the_consent_page_only_offers_scopes_under_the_ceiling(harness: Harness) -> None:
    client = harness.add_client()
    client.allowed_scopes = ["videos:read", "catalog:read"]

    request_id = await harness.request_id(client, scope="videos:read videos:create catalog:read")
    view = await harness.server.consent(USER, request_id)

    assert [scope.scope for scope in view.scopes] == ["catalog:read", "videos:read"]


async def test_a_request_with_no_allowed_scope_is_redirected_with_invalid_scope(harness: Harness) -> None:
    client = harness.add_client()
    client.allowed_scopes = ["catalog:read"]

    location = await harness.server.authorize(harness.query(client, scope="videos:create"))

    assert location.startswith(REDIRECT)
    assert query_of(location)["error"] == "invalid_scope"


async def test_the_consent_page_drops_scopes_above_a_ceiling_lowered_after_the_request(harness: Harness) -> None:
    client = harness.add_client()
    request_id = await harness.request_id(client, scope="videos:read videos:create catalog:read")
    client.allowed_scopes = ["catalog:read"]

    view = await harness.server.consent(USER, request_id)

    assert [scope.scope for scope in view.scopes] == ["catalog:read"]


async def test_consent_cannot_approve_beyond_a_ceiling_lowered_while_the_page_was_open(harness: Harness) -> None:
    client = harness.add_client()
    request_id = await harness.request_id(client)
    client.allowed_scopes = ["videos:read"]

    with pytest.raises(ScopeNotAllowedError):
        await harness.approve(
            USER, request_id, ConsentApproveRequest.model_validate({"scopes": list(WIDE), "dailyCreditLimit": 50})
        )

    assert harness.world.grants == {}


async def test_the_code_exchange_issues_only_scopes_under_the_ceiling(harness: Harness) -> None:
    client = harness.add_client()
    code = await harness.code(client)
    client.allowed_scopes = ["videos:read"]

    issued = await harness.server.token(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": VERIFIER,
            "resource": "https://mcp.motionile.test/mcp",
        },
        harness.credentials(client),
    )

    assert issued.scope == "videos:read"


async def test_refresh_rechecks_the_ceiling(harness: Harness) -> None:
    client = harness.add_client()
    tokens = await harness.tokens(client)
    client.allowed_scopes = ["videos:read"]

    with pytest.raises(OAuthProtocolError) as refused:
        await harness.refresh(client, tokens.refresh_token, scope="videos:create")
    assert refused.value.error == "invalid_scope"

    rotated = await harness.refresh(client, tokens.refresh_token)
    assert rotated.scope == "videos:read"


async def test_refresh_fails_once_the_ceiling_leaves_nothing(harness: Harness) -> None:
    client = harness.add_client()
    tokens = await harness.tokens(client)
    client.allowed_scopes = ["catalog:read"]

    with pytest.raises(OAuthProtocolError) as refused:
        await harness.refresh(client, tokens.refresh_token)

    assert refused.value.error == "invalid_grant"


async def test_lowering_the_ceiling_narrows_live_grants_and_their_access_tokens(harness: Harness) -> None:
    client = harness.add_client()
    tokens = await harness.tokens(client)
    before = await harness.service.authenticate_bearer(tokens.access_token)
    assert before.scopes == frozenset(WIDE)

    narrowed, revoked = await set_ceiling(harness, client, "videos:read")

    (grant,) = harness.world.grants.values()
    assert (narrowed, revoked) == (1, 0)
    assert grant.scopes == ["videos:read"]
    assert grant.revoked_at is None
    after = await harness.service.authenticate_bearer(tokens.access_token)
    assert after.scopes == frozenset({"videos:read"})
    assert "integrations.client.scopes_changed" in harness.world.actions()


async def test_lowering_the_ceiling_below_every_scope_of_a_grant_revokes_it(harness: Harness) -> None:
    client = harness.add_client()
    tokens = await harness.tokens(client)

    narrowed, revoked = await set_ceiling(harness, client, "catalog:read")

    (grant,) = harness.world.grants.values()
    assert (narrowed, revoked) == (0, 1)
    assert grant.revoke_reason == "scope_ceiling"
    assert all(token.revoked_at is not None for token in harness.world.tokens.values())
    with pytest.raises(InvalidTokenError):
        await harness.service.authenticate_bearer(tokens.access_token)


async def test_raising_the_ceiling_never_widens_an_existing_grant(harness: Harness) -> None:
    client = harness.add_client()
    await harness.tokens(client)
    await set_ceiling(harness, client, "videos:read")

    await set_ceiling(harness, client)

    (grant,) = harness.world.grants.values()
    assert grant.scopes == ["videos:read"]
    assert client.allowed_scopes is None


async def test_changing_the_ceiling_needs_a_recent_authentication_and_a_change(harness: Harness) -> None:
    client = harness.add_client()

    with pytest.raises(ReauthenticationRequiredError):
        await harness.admin.set_allowed_scopes(ADMIN, client.id, ceiling("videos:read"), family_id=FAMILY)

    await harness.prove(ADMIN_FAMILY)
    with pytest.raises(ClientStateConflictError):
        await harness.admin.set_allowed_scopes(ADMIN, client.id, ceiling(), family_id=ADMIN_FAMILY)


async def test_the_audit_records_both_ceilings_and_the_reason(harness: Harness) -> None:
    client = harness.add_client()
    await set_ceiling(harness, client, "videos:read", "catalog:read")

    (event,) = [event for event in harness.world.audit if event.action == "integrations.client.scopes_changed"]
    assert event.actor_user_id == ADMIN
    assert event.metadata["previousScopes"] is None
    assert event.metadata["allowedScopes"] == ["catalog:read", "videos:read"]
    assert event.metadata["reason"] == "least privilege"
    view = await harness.admin.client(client.id)
    assert view.allowed_scopes == ["catalog:read", "videos:read"]


async def test_a_manual_client_can_be_created_with_a_ceiling(harness: Harness) -> None:
    created = await harness.admin.create_manual(
        ADMIN,
        ManualClientCreateRequest.model_validate(
            {"name": "Partner", "redirectUris": [REDIRECT], "allowedScopes": ["videos:read", "catalog:read"]}
        ),
    )

    assert created.client.allowed_scopes == ["catalog:read", "videos:read"]


def test_the_ceiling_request_refuses_unknown_and_repeated_scopes() -> None:
    with pytest.raises(ValueError, match="unique"):
        ClientScopesRequest.model_validate({"allowedScopes": ["videos:read", "videos:read"], "reason": "x"})
    with pytest.raises(ValueError, match="allowedScopes"):
        ClientScopesRequest.model_validate({"allowedScopes": ["offline_access"], "reason": "x"})
