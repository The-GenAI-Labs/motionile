from motionile.core.resources import Resources
from motionile.core.security.jwt import AccessTokens
from motionile.modules.audit import record
from motionile.modules.integrations.admin_service import IntegrationsAdminService
from motionile.modules.integrations.cache import PrincipalCache
from motionile.modules.integrations.client_assertions import ClientAssertions, ClientKeys
from motionile.modules.integrations.client_metadata import JWKS_ACCEPT, SafeDocumentFetcher
from motionile.modules.integrations.deps import IntegrationsDeps
from motionile.modules.integrations.domain import IntegrationsConfig
from motionile.modules.integrations.oauth_server import AuthorizationServer
from motionile.modules.integrations.repository import SqlIntegrationsRepository
from motionile.modules.integrations.runtime import PlatformLimitsReader
from motionile.modules.integrations.service import IntegrationsService
from motionile.modules.integrations.tokens import McpAccessTokens

DEPS_KEY = "integrations.deps"


def build_access_tokens(resources: Resources, config: IntegrationsConfig) -> McpAccessTokens:
    ring = AccessTokens(resources.settings.auth, resources.clock, resources.redis_store)
    current_kid = resources.settings.auth.jwt_current_kid if resources.settings.auth.jwt_keys else "local"
    return McpAccessTokens(
        keys=ring.keys,
        current_kid=current_kid,
        issuer=config.issuer,
        audience=config.resource_url,
        lifetime_seconds=config.access_token_seconds,
        clock=resources.clock,
    )


def build_deps(resources: Resources) -> IntegrationsDeps:
    config = IntegrationsConfig.from_settings(resources.settings)
    return IntegrationsDeps(
        transaction=resources.database.transaction,
        store_factory=SqlIntegrationsRepository,
        redis=resources.redis_store,
        clock=resources.clock,
        limits=PlatformLimitsReader(resources.redis_store),
        tokens=build_access_tokens(resources, config),
        config=config,
        fetcher=SafeDocumentFetcher(resources.http_client),
        audit=record,
        cache=PrincipalCache(resources.redis_store, config.deny_ttl),
        assertions=ClientAssertions(
            ClientKeys(SafeDocumentFetcher(resources.http_client, accept=JWKS_ACCEPT), resources.redis_store),
            resources.redis_store,
            resources.clock,
            config.token_endpoint,
        ),
    )


def integrations_deps_for(resources: Resources) -> IntegrationsDeps:
    return resources.shared_instance(DEPS_KEY, lambda: build_deps(resources))


def integrations_service_for(resources: Resources) -> IntegrationsService:
    return IntegrationsService(integrations_deps_for(resources))


def authorization_server_for(resources: Resources) -> AuthorizationServer:
    return AuthorizationServer(integrations_deps_for(resources))


def integrations_admin_service_for(resources: Resources) -> IntegrationsAdminService:
    return IntegrationsAdminService(integrations_deps_for(resources))
