from motionile.modules.integrations.admin_router import integrations_admin_router
from motionile.modules.integrations.dependencies import IntegrationsServiceDep
from motionile.modules.integrations.domain import IntegrationPrincipal
from motionile.modules.integrations.exceptions import DailyLimitExceededError, InvalidTokenError
from motionile.modules.integrations.factory import integrations_service_for
from motionile.modules.integrations.hooks import register_hooks
from motionile.modules.integrations.models import (
    GRANT_REVOKE_REASONS,
    INTEGRATION_SCOPES,
    ApiKey,
    IntegrationUsage,
    McpClient,
    McpGrant,
    McpRefreshToken,
)
from motionile.modules.integrations.oauth_router import oauth_consent_router, oauth_discovery_router, oauth_router
from motionile.modules.integrations.router import integrations_router
from motionile.modules.integrations.scopes import DEFAULT_SCOPES, SCOPE_DESCRIPTIONS
from motionile.modules.integrations.service import IntegrationsService
from motionile.modules.integrations.tokens import McpAccessClaims

__all__ = [
    "DEFAULT_SCOPES",
    "GRANT_REVOKE_REASONS",
    "INTEGRATION_SCOPES",
    "SCOPE_DESCRIPTIONS",
    "ApiKey",
    "DailyLimitExceededError",
    "IntegrationPrincipal",
    "IntegrationUsage",
    "IntegrationsService",
    "IntegrationsServiceDep",
    "InvalidTokenError",
    "McpAccessClaims",
    "McpClient",
    "McpGrant",
    "McpRefreshToken",
    "integrations_admin_router",
    "integrations_router",
    "integrations_service_for",
    "oauth_consent_router",
    "oauth_discovery_router",
    "oauth_router",
]

register_hooks()
