from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fakeredis.aioredis import FakeRedis
from tests.fakes.integrations import IntegrationsWorld, ScriptedFetcher, StaticLimits

from motionile.core.clock import FrozenClock
from motionile.core.ids import new_id
from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.core.security.reauthentication import RecentAuthentications
from motionile.core.security.tokens import token_hash
from motionile.modules.audit import AuditContext
from motionile.modules.integrations.admin_service import IntegrationsAdminService
from motionile.modules.integrations.cache import PrincipalCache
from motionile.modules.integrations.client_assertions import ClientAssertions, ClientKeys
from motionile.modules.integrations.deps import IntegrationsDeps
from motionile.modules.integrations.domain import IntegrationsConfig
from motionile.modules.integrations.models import McpClient
from motionile.modules.integrations.oauth_schemas import TokenResponse
from motionile.modules.integrations.oauth_server import AuthorizationQuery, AuthorizationServer, ClientCredentials
from motionile.modules.integrations.pkce import s256_challenge
from motionile.modules.integrations.schemas import (
    ApiKeyCreatedView,
    ApiKeyCreateRequest,
    ConsentApproveRequest,
    ConsentRedirectView,
)
from motionile.modules.integrations.service import IntegrationsService
from motionile.modules.integrations.tokens import McpAccessTokens

NOW = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
ISSUER = "https://api.motionile.test"
RESOURCE = "https://mcp.motionile.test/mcp"
CONSENT = "https://motionile.test/oauth/consent"
REDIRECT = "https://client.example/callback"
VERIFIER = "v" * 64
SIGNING_KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
USER = UUID("0199eb00-0000-7000-8000-0000000000a1")
OTHER_USER = UUID("0199eb00-0000-7000-8000-0000000000a2")
FAMILY = UUID("0199eb00-0000-7000-8000-0000000000f1")
VERIFIED_CIMD = "https://claude.ai/oauth/mcp-oauth-client-metadata"
PUBLIC_METHOD = "none"
BASIC_METHOD = "client_secret_basic"
POST_METHOD = "client_secret_post"
CLIENT_CREDENTIAL = "s3cret"


def config() -> IntegrationsConfig:
    return IntegrationsConfig(
        issuer=ISSUER,
        resource_url=RESOURCE,
        consent_url=CONSENT,
        documentation_url="https://motionile.test/integrations/mcp",
        access_token_seconds=3600,
        refresh_idle=timedelta(days=30),
        grant_lifetime=timedelta(days=90),
        verified_client_ids=frozenset({VERIFIED_CIMD}),
        require_resource_on_refresh=False,
    )


def query_of(url: str) -> dict[str, str]:
    return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}


@dataclass
class Harness:
    world: IntegrationsWorld
    clock: FrozenClock
    redis: RedisStore
    fetcher: ScriptedFetcher
    jwks: ScriptedFetcher
    limits: StaticLimits
    deps: IntegrationsDeps
    server: AuthorizationServer
    service: IntegrationsService
    admin: IntegrationsAdminService

    def add_user(self, user_id: UUID = USER, status: str = "active") -> UUID:
        self.world.users[user_id] = status
        return user_id

    async def prove(self, family_id: UUID = FAMILY) -> None:
        await RecentAuthentications(self.redis, self.clock).record(family_id, "password")

    async def approve(
        self, user_id: UUID, request_id: str, body: ConsentApproveRequest, context: AuditContext | None = None
    ) -> ConsentRedirectView:
        await self.prove()
        return await self.server.approve(user_id, request_id, body, context, family_id=FAMILY)

    async def create_api_key(
        self, user_id: UUID, body: ApiKeyCreateRequest, context: AuditContext | None = None
    ) -> ApiKeyCreatedView:
        await self.prove()
        return await self.service.create_api_key(user_id, body, context, family_id=FAMILY)

    def add_client(  # noqa: PLR0913
        self,
        *,
        client_id: str = "dynamic-client",
        redirect_uris: tuple[str, ...] = (REDIRECT,),
        method: str = "none",
        secret: str | None = None,
        registration_type: str = "dynamic",
        verified: bool = False,
    ) -> McpClient:
        client = McpClient(
            id=new_id(),
            client_id=client_id,
            registration_type=registration_type,
            name="Example client",
            redirect_uris=list(redirect_uris),
            grant_types=["authorization_code", "refresh_token"],
            token_endpoint_auth_method=method,
            client_secret_hash=token_hash(secret) if secret is not None else None,
            metadata_={},
            is_verified=verified,
            created_at=self.clock.now(),
            updated_at=self.clock.now(),
        )
        self.world.clients[client.id] = client
        return client

    def query(self, client: McpClient, **overrides: str | None) -> AuthorizationQuery:
        values: dict[str, str | None] = {
            "client_id": client.client_id,
            "redirect_uri": client.redirect_uris[0],
            "response_type": "code",
            "code_challenge": s256_challenge(VERIFIER),
            "code_challenge_method": "S256",
            "resource": RESOURCE,
            "scope": "videos:read videos:create offline_access",
            "state": "state-123",
        }
        values.update(overrides)
        return AuthorizationQuery(
            client_id=values["client_id"],
            redirect_uri=values["redirect_uri"],
            response_type=values["response_type"],
            code_challenge=values["code_challenge"],
            code_challenge_method=values["code_challenge_method"],
            resource=values["resource"],
            scope=values["scope"],
            state=values["state"],
        )

    async def request_id(self, client: McpClient, **overrides: str | None) -> str:
        location = await self.server.authorize(self.query(client, **overrides))
        assert location.startswith(f"{CONSENT}?request=")
        return query_of(location)["request"]

    async def code(
        self,
        client: McpClient,
        *,
        user_id: UUID = USER,
        scopes: tuple[str, ...] = ("videos:read", "videos:create"),
        limit: int = 300,
        **overrides: str | None,
    ) -> str:
        request_id = await self.request_id(client, **overrides)
        approved = await self.approve(
            user_id,
            request_id,
            ConsentApproveRequest.model_validate({"scopes": list(scopes), "dailyCreditLimit": limit}),
        )
        return query_of(approved.redirect_url)["code"]

    async def tokens(self, client: McpClient, *, user_id: UUID = USER, secret: str | None = None) -> TokenResponse:
        code = await self.code(client, user_id=user_id)
        return await self.server.token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": client.redirect_uris[0],
                "code_verifier": VERIFIER,
                "resource": RESOURCE,
            },
            self.credentials(client, secret),
        )

    @staticmethod
    def credentials(client: McpClient, secret: str | None = None) -> ClientCredentials:
        if secret is None:
            return ClientCredentials(client_id=client.client_id, client_secret=None, method="none")
        return ClientCredentials(client_id=client.client_id, client_secret=secret, method="post")

    async def refresh(self, client: McpClient, refresh_token: str, **extra: str) -> TokenResponse:
        return await self.server.token(
            {"grant_type": "refresh_token", "refresh_token": refresh_token, **extra}, self.credentials(client)
        )


def build_harness() -> Harness:
    world = IntegrationsWorld()
    clock = FrozenClock(NOW)
    redis = RedisStore(FakeRedis(), RedisKeyBuilder("test"))
    fetcher = ScriptedFetcher()
    jwks = ScriptedFetcher()
    limits = StaticLimits()
    settings = config()
    tokens = McpAccessTokens(
        keys={"k1": SIGNING_KEY},
        current_kid="k1",
        issuer=ISSUER,
        audience=RESOURCE,
        lifetime_seconds=settings.access_token_seconds,
        clock=clock,
    )
    deps = IntegrationsDeps(
        transaction=world.transaction,
        store_factory=world.store,
        redis=redis,
        clock=clock,
        limits=limits,
        tokens=tokens,
        config=settings,
        fetcher=fetcher,
        audit=world.record,
        cache=PrincipalCache(redis, settings.deny_ttl),
        assertions=ClientAssertions(ClientKeys(jwks, redis), redis, clock, settings.token_endpoint),
    )
    return Harness(
        world=world,
        clock=clock,
        redis=redis,
        fetcher=fetcher,
        jwks=jwks,
        limits=limits,
        deps=deps,
        server=AuthorizationServer(deps),
        service=IntegrationsService(deps),
        admin=IntegrationsAdminService(deps),
    )
