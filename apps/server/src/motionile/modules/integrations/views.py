from datetime import datetime
from typing import cast

from motionile.modules.integrations.client_metadata import is_document_client_id
from motionile.modules.integrations.models import ApiKey, McpClient, McpGrant
from motionile.modules.integrations.redirects import host_of
from motionile.modules.integrations.schemas import (
    AdminClientView,
    ApiKeyView,
    ClientAuthMethodName,
    GrantView,
    RegistrationTypeName,
)


def client_host(client: McpClient) -> str | None:
    return host_of(client.client_id) if is_document_client_id(client.client_id) else None


def grant_view(grant: McpGrant, client: McpClient) -> GrantView:
    return GrantView(
        id=grant.id,
        client_name=client.name,
        client_id=client.client_id,
        client_host=client_host(client),
        verified=client.is_verified,
        scopes=list(grant.scopes),
        daily_credit_limit=grant.daily_credit_limit,
        connected_at=grant.created_at,
        last_used_at=grant.last_used_at,
        expires_at=grant.expires_at,
    )


def api_key_view(key: ApiKey, now: datetime) -> ApiKeyView:
    return ApiKeyView(
        id=key.id,
        name=key.name,
        prefix=key.prefix,
        scopes=list(key.scopes),
        daily_credit_limit=key.daily_credit_limit,
        last_used_at=key.last_used_at,
        expires_at=key.expires_at,
        expired=key.expires_at is not None and key.expires_at <= now,
        created_at=key.created_at,
    )


def admin_client_view(client: McpClient, live_grants: int) -> AdminClientView:
    return AdminClientView(
        id=client.id,
        client_id=client.client_id,
        name=client.name,
        registration_type=cast("RegistrationTypeName", client.registration_type),
        token_endpoint_auth_method=cast("ClientAuthMethodName", client.token_endpoint_auth_method),
        jwks_uri=client.jwks_uri,
        allowed_scopes=list(client.allowed_scopes) if client.allowed_scopes is not None else None,
        redirect_uris=list(client.redirect_uris),
        client_uri=client.client_uri,
        verified=client.is_verified,
        blocked_at=client.blocked_at,
        block_reason=client.block_reason,
        live_grants=live_grants,
        last_used_at=client.last_used_at,
        created_at=client.created_at,
    )
