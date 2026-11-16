import hmac
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal
from urllib.parse import urlencode, urlsplit, urlunsplit
from uuid import UUID

import structlog
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import canonical_resource_url
from motionile.core.ids import new_id
from motionile.core.security.reauthentication import RecentAuthentications
from motionile.core.security.tokens import random_token, token_hash
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.integrations.client_assertions import ASSERTION_ALGORITHMS
from motionile.modules.integrations.client_metadata import (
    AUTH_METHODS as SUPPORTED_AUTH_METHODS,
)
from motionile.modules.integrations.client_metadata import (
    PRIVATE_KEY_JWT,
    PUBLIC_CLIENT,
    ClientDescription,
    RegistrationMetadataError,
    cache_lifetime,
    describe_document,
    describe_registration,
    is_document_client_id,
)
from motionile.modules.integrations.deps import IntegrationsDeps
from motionile.modules.integrations.domain import (
    AUTHORIZATION_CODE_TTL,
    AUTHORIZATION_REQUEST_TTL,
    REFRESH_GRACE,
    USED_CODE_TTL,
    RevokeReason,
)
from motionile.modules.integrations.exceptions import (
    AuthorizationRequestError,
    ClientBlockedError,
    ClientDocumentError,
    ConsentRequestNotFoundError,
    DailyCreditLimitTooHighError,
    GrantLimitReachedError,
    InvalidClientError,
    InvalidTokenError,
    OAuthProtocolError,
    ScopeNotAllowedError,
    ScopeNotRequestedError,
)
from motionile.modules.integrations.models import McpClient, McpGrant, McpRefreshToken
from motionile.modules.integrations.oauth_schemas import (
    AuthorizationServerMetadata,
    ClientRegistrationResponse,
    TokenResponse,
)
from motionile.modules.integrations.pkce import S256, valid_challenge, verifier_matches
from motionile.modules.integrations.ports import IntegrationsStore
from motionile.modules.integrations.redirects import host_of, only_loopback, redirect_matches
from motionile.modules.integrations.revocation import revoke_grant
from motionile.modules.integrations.schemas import (
    ConsentApproveRequest,
    ConsentClientView,
    ConsentRedirectView,
    ConsentRequestView,
    DailyLimitBounds,
    ExistingGrantView,
    RegistrationTypeName,
    ScopeView,
)
from motionile.modules.integrations.scopes import (
    DEFAULT_SCOPES,
    SCOPE_DESCRIPTIONS,
    SUPPORTED_SCOPES,
    UnknownScopeError,
    canonical_scopes,
    client_ceiling,
    parse_scope_parameter,
    scope_string,
)
from motionile.modules.integrations.views import client_host

REQUEST_NAMESPACE: Final = "integrations.oauth_request"
CODE_NAMESPACE: Final = "integrations.oauth_code"
USED_CODE_NAMESPACE: Final = "integrations.oauth_code_used"
REQUEST_ID_PATTERN: Final = re.compile(r"^[A-Za-z0-9_-]{43}$")
MAX_STATE_LENGTH: Final = 1024
MAX_SECRET_LENGTH: Final = 256
MAX_OPAQUE_TOKEN_LENGTH: Final = 256
MAX_CLIENT_ID_LENGTH: Final = 2048
MAX_REVOCATION_TOKEN_LENGTH: Final = 4096
ACTIVE_USER: Final = "active"
GRANT_TYPES: Final = ("authorization_code", "refresh_token")
AUTH_METHODS: Final = list(SUPPORTED_AUTH_METHODS)
CLIENT_AUTH_HEADER_METHODS: Final = frozenset({"client_secret_basic", "client_secret_post"})

logger = structlog.get_logger(__name__)

type CredentialMethod = Literal["none", "basic", "post", "jwt"]


class StoredModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PendingAuthorization(StoredModel):
    request_id: str
    client_pk: UUID
    client_id: str
    redirect_uri: str
    state: str | None
    code_challenge: str
    resource: str
    scopes: list[str]
    user_id: UUID | None
    expires_at: datetime


class IssuedCode(StoredModel):
    client_pk: UUID
    redirect_uri: str
    code_challenge: str
    resource: str
    scopes: list[str]
    user_id: UUID
    grant_id: UUID


@dataclass(frozen=True, slots=True)
class AuthorizationQuery:
    client_id: str | None = None
    redirect_uri: str | None = None
    response_type: str | None = None
    code_challenge: str | None = None
    code_challenge_method: str | None = None
    resource: str | None = None
    scope: str | None = None
    state: str | None = None
    duplicated: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class ClientCredentials:
    client_id: str | None
    client_secret: str | None
    method: CredentialMethod
    assertion: str | None = None


def with_query(uri: str, parameters: Mapping[str, str | None]) -> str:
    parts = urlsplit(uri)
    added = urlencode({name: value for name, value in parameters.items() if value is not None})
    query = f"{parts.query}&{added}" if parts.query else added
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def same_resource(value: str, expected: str) -> bool:
    try:
        return canonical_resource_url(value) == expected
    except ValueError:
        return False


def protocol_error(error: str, description: str) -> OAuthProtocolError:
    return OAuthProtocolError(error, description)


class AuthorizationServer:
    def __init__(self, deps: IntegrationsDeps) -> None:
        self.deps = deps
        self.config = deps.config

    def store(self, session: AsyncSession) -> IntegrationsStore:
        return self.deps.store_factory(session)

    def metadata(self) -> AuthorizationServerMetadata:
        issuer = self.config.issuer
        return AuthorizationServerMetadata(
            issuer=issuer,
            authorization_endpoint=f"{issuer}/v1/oauth/authorize",
            token_endpoint=f"{issuer}/v1/oauth/token",
            registration_endpoint=f"{issuer}/v1/oauth/register",
            revocation_endpoint=f"{issuer}/v1/oauth/revoke",
            scopes_supported=list(SUPPORTED_SCOPES),
            response_types_supported=["code"],
            response_modes_supported=["query"],
            grant_types_supported=list(GRANT_TYPES),
            code_challenge_methods_supported=[S256],
            token_endpoint_auth_methods_supported=list(AUTH_METHODS),
            revocation_endpoint_auth_methods_supported=list(AUTH_METHODS),
            token_endpoint_auth_signing_alg_values_supported=list(ASSERTION_ALGORITHMS),
            revocation_endpoint_auth_signing_alg_values_supported=list(ASSERTION_ALGORITHMS),
            client_id_metadata_document_supported=True,
            authorization_response_iss_parameter_supported=True,
            service_documentation=self.config.documentation_url,
        )

    def error_page(self, error: str) -> str:
        return with_query(self.config.consent_url, {"error": error})

    def redirect_url(self, redirect_uri: str, parameters: Mapping[str, str | None]) -> str:
        return with_query(redirect_uri, {**parameters, "iss": self.config.issuer})

    def request_key(self, request_id: str) -> str:
        return self.deps.redis.keys.key(REQUEST_NAMESPACE, request_id)

    def code_key(self, code: str) -> str:
        return self.deps.redis.keys.key(CODE_NAMESPACE, token_hash(code).hex())

    def used_code_key(self, code: str) -> str:
        return self.deps.redis.keys.key(USED_CODE_NAMESPACE, token_hash(code).hex())

    async def audit(  # noqa: PLR0913
        self,
        session: AsyncSession,
        action: str,
        *,
        user_id: UUID | None,
        target: tuple[str, UUID],
        context: AuditContext | None = None,
        metadata: dict[str, object] | None = None,
    ) -> None:
        await self.deps.audit(
            session,
            AuditEvent(
                action=action,
                actor_type=ActorType.USER if user_id is not None else ActorType.SYSTEM,
                actor_user_id=user_id,
                target_type=target[0],
                target_id=str(target[1]),
                metadata=dict(metadata or {}),
            ),
            context,
        )

    async def authorize(self, query: AuthorizationQuery) -> str:
        try:
            client, redirect_uri = await self.authorization_client(query)
        except AuthorizationRequestError as error:
            return self.error_page(error.error)
        state = query.state if query.state is not None and len(query.state) <= MAX_STATE_LENGTH else None
        try:
            pending = self.pending_authorization(query, client, redirect_uri)
        except AuthorizationRequestError as error:
            return self.redirect_url(
                redirect_uri, {"error": error.error, "error_description": error.description, "state": state}
            )
        await self.deps.redis.set(
            self.request_key(pending.request_id), pending.model_dump_json(), ttl=AUTHORIZATION_REQUEST_TTL
        )
        return with_query(self.config.consent_url, {"request": pending.request_id})

    async def authorization_client(self, query: AuthorizationQuery) -> tuple[McpClient, str]:
        if {"client_id", "redirect_uri"} & query.duplicated:
            raise AuthorizationRequestError("invalid_request", "repeated parameter", redirectable=False)
        client_id = query.client_id
        if not client_id or len(client_id) > MAX_CLIENT_ID_LENGTH:
            raise AuthorizationRequestError("invalid_client", "client_id is required", redirectable=False)
        client = await self.resolve_client(client_id)
        if client is None:
            raise AuthorizationRequestError("invalid_client", "unknown client", redirectable=False)
        redirect_uri = query.redirect_uri
        if not redirect_uri or not redirect_matches(client.redirect_uris, redirect_uri):
            raise AuthorizationRequestError(
                "invalid_redirect_uri", "redirect_uri is not registered", redirectable=False
            )
        return client, redirect_uri

    def pending_authorization(
        self, query: AuthorizationQuery, client: McpClient, redirect_uri: str
    ) -> PendingAuthorization:
        if query.duplicated:
            raise AuthorizationRequestError("invalid_request", "repeated parameter", redirectable=True)
        if client.blocked_at is not None:
            raise AuthorizationRequestError("access_denied", "this client has been blocked", redirectable=True)
        if query.response_type != "code":
            raise AuthorizationRequestError(
                "unsupported_response_type", "only response_type=code is supported", redirectable=True
            )
        if "authorization_code" not in client.grant_types:
            raise AuthorizationRequestError("unauthorized_client", "client may not use this grant", redirectable=True)
        if query.code_challenge_method != S256 or query.code_challenge is None:
            raise AuthorizationRequestError("invalid_request", "PKCE with S256 is required", redirectable=True)
        if not valid_challenge(query.code_challenge):
            raise AuthorizationRequestError("invalid_request", "code_challenge is malformed", redirectable=True)
        if query.state is not None and len(query.state) > MAX_STATE_LENGTH:
            raise AuthorizationRequestError("invalid_request", "state is too long", redirectable=True)
        if query.resource is None or not same_resource(query.resource, self.config.resource_url):
            raise AuthorizationRequestError(
                "invalid_target", "resource must be the Motionile MCP server", redirectable=True
            )
        try:
            scopes = parse_scope_parameter(query.scope)
        except UnknownScopeError as error:
            raise AuthorizationRequestError("invalid_scope", "unknown scope requested", redirectable=True) from error
        ceiling = client_ceiling(client)
        scopes = tuple(scope for scope in scopes if scope in ceiling)
        if not scopes:
            raise AuthorizationRequestError(
                "invalid_scope", "none of the requested scopes is allowed for this client", redirectable=True
            )
        return PendingAuthorization(
            request_id=random_token(),
            client_pk=client.id,
            client_id=client.client_id,
            redirect_uri=redirect_uri,
            state=query.state,
            code_challenge=query.code_challenge,
            resource=self.config.resource_url,
            scopes=list(scopes),
            user_id=None,
            expires_at=self.deps.clock.now() + AUTHORIZATION_REQUEST_TTL,
        )

    async def resolve_client(self, client_id: str) -> McpClient | None:
        async with self.deps.transaction() as session:
            existing = await self.store(session).client_by_client_id(client_id)
        if not is_document_client_id(client_id):
            return existing
        now = self.deps.clock.now()
        if existing is not None and (
            existing.registration_type != "metadata_document"
            or (existing.metadata_expires_at is not None and existing.metadata_expires_at > now)
        ):
            return existing
        try:
            fetched = await self.deps.fetcher.fetch(client_id)
            description = describe_document(client_id, fetched.body)
        except ClientDocumentError as error:
            logger.info("integrations.client_document_rejected", reason=error.description)
            return None
        expires_at = now + cache_lifetime(fetched.cache_control)
        try:
            return await self.save_document_client(client_id, description, now, expires_at)
        except IntegrityError:
            async with self.deps.transaction() as session:
                return await self.store(session).client_by_client_id(client_id)

    async def save_document_client(
        self, client_id: str, description: ClientDescription, now: datetime, expires_at: datetime
    ) -> McpClient:
        async with self.deps.transaction() as session:
            store = self.store(session)
            client = await store.client_by_client_id(client_id, lock=True)
            if client is None:
                client = McpClient(
                    id=new_id(),
                    client_id=client_id,
                    registration_type="metadata_document",
                    is_verified=client_id in self.config.verified_client_ids,
                    token_endpoint_auth_method=description.token_endpoint_auth_method,
                    client_secret_hash=None,
                    created_at=now,
                    updated_at=now,
                    **self.description_fields(description),
                    metadata_fetched_at=now,
                    metadata_expires_at=expires_at,
                )
                await store.add_client(client)
                return client
            for name, value in self.description_fields(description).items():
                setattr(client, name, value)
            client.token_endpoint_auth_method = description.token_endpoint_auth_method
            client.metadata_fetched_at = now
            client.metadata_expires_at = expires_at
            client.updated_at = now
            return client

    @staticmethod
    def description_fields(description: ClientDescription) -> dict[str, object]:
        return {
            "name": description.name,
            "redirect_uris": list(description.redirect_uris),
            "grant_types": list(description.grant_types),
            "client_uri": description.client_uri,
            "logo_uri": description.logo_uri,
            "software_id": description.software_id,
            "software_version": description.software_version,
            "jwks_uri": description.jwks_uri,
            "metadata_": dict(description.metadata),
        }

    async def pending(self, user_id: UUID, request_id: str) -> PendingAuthorization:
        if REQUEST_ID_PATTERN.fullmatch(request_id) is None:
            raise ConsentRequestNotFoundError
        raw = await self.deps.redis.get(self.request_key(request_id))
        if raw is None:
            raise ConsentRequestNotFoundError
        try:
            pending = PendingAuthorization.model_validate_json(raw)
        except ValidationError as error:
            raise ConsentRequestNotFoundError from error
        if pending.user_id is not None and pending.user_id != user_id:
            raise ConsentRequestNotFoundError
        if pending.user_id is None:
            remaining = pending.expires_at - self.deps.clock.now()
            if remaining.total_seconds() <= 0:
                raise ConsentRequestNotFoundError
            pending = pending.model_copy(update={"user_id": user_id})
            await self.deps.redis.set(self.request_key(request_id), pending.model_dump_json(), ttl=remaining)
        return pending

    async def take_pending(self, user_id: UUID, request_id: str) -> PendingAuthorization:
        pending = await self.pending(user_id, request_id)
        if await self.deps.redis.take(self.request_key(request_id)) is None:
            raise ConsentRequestNotFoundError
        return pending

    async def consent(self, user_id: UUID, request_id: str) -> ConsentRequestView:
        pending = await self.pending(user_id, request_id)
        async with self.deps.transaction() as session:
            store = self.store(session)
            client = await store.client(pending.client_pk)
            if client is None:
                raise ConsentRequestNotFoundError
            existing = await store.live_grant(user_id, client.id)
            limits = await self.deps.limits.limits(session)
        live = existing is not None and existing.expires_at > self.deps.clock.now()
        ceiling = client_ceiling(client)
        return ConsentRequestView(
            request_id=pending.request_id,
            client=ConsentClientView(
                name=client.name,
                client_id=client.client_id,
                client_host=client_host(client),
                redirect_host=host_of(pending.redirect_uri),
                redirect_uri=pending.redirect_uri,
                verified=client.is_verified,
                registration_type=self.registration_type(client),
                client_uri=client.client_uri,
                localhost_only=only_loopback([pending.redirect_uri]),
            ),
            scopes=[
                ScopeView(
                    scope=scope,
                    label=SCOPE_DESCRIPTIONS[scope].label,
                    description=SCOPE_DESCRIPTIONS[scope].description,
                    spends_credits=SCOPE_DESCRIPTIONS[scope].spends_credits,
                    writes=SCOPE_DESCRIPTIONS[scope].writes,
                    preselected=scope in DEFAULT_SCOPES,
                )
                for scope in pending.scopes
                if scope in ceiling
            ],
            daily_credit_limit=DailyLimitBounds(
                default=existing.daily_credit_limit if existing is not None and live else limits.clamped_default(),
                maximum=limits.max_daily_credit_limit,
            ),
            existing_grant=ExistingGrantView(
                id=existing.id,
                scopes=list(existing.scopes),
                daily_credit_limit=existing.daily_credit_limit,
                connected_at=existing.created_at,
            )
            if existing is not None and live
            else None,
            expires_at=pending.expires_at,
        )

    @staticmethod
    def registration_type(client: McpClient) -> RegistrationTypeName:
        if client.registration_type == "metadata_document":
            return "metadata_document"
        if client.registration_type == "manual":
            return "manual"
        return "dynamic"

    async def approve(
        self,
        user_id: UUID,
        request_id: str,
        body: ConsentApproveRequest,
        context: AuditContext | None = None,
        *,
        family_id: UUID | None,
    ) -> ConsentRedirectView:
        await RecentAuthentications(self.deps.redis, self.deps.clock).require_family(family_id)
        pending = await self.pending(user_id, request_id)
        requested = set(pending.scopes)
        if not set(body.scopes) <= requested:
            raise ScopeNotRequestedError
        scopes = canonical_scopes(body.scopes)
        now = self.deps.clock.now()
        async with self.deps.transaction() as session:
            store = self.store(session)
            limits = await self.deps.limits.limits(session)
            if body.daily_credit_limit > limits.max_daily_credit_limit:
                raise DailyCreditLimitTooHighError(extensions={"maximum": limits.max_daily_credit_limit})
            client = await store.client(pending.client_pk, lock=True)
            if client is None:
                raise ConsentRequestNotFoundError
            if client.blocked_at is not None:
                raise ClientBlockedError
            if not set(scopes) <= client_ceiling(client):
                raise ScopeNotAllowedError
            if await store.user_status(user_id) != ACTIVE_USER:
                raise InvalidTokenError
            grant = await store.live_grant(user_id, client.id, lock=True)
            if grant is None and await store.live_grant_count(user_id, now) >= limits.max_clients_per_user:
                raise GrantLimitReachedError(extensions={"maximum": limits.max_clients_per_user})
            await self.take_pending(user_id, request_id)
            if grant is None:
                grant = McpGrant(
                    id=new_id(),
                    user_id=user_id,
                    client_id=client.id,
                    scopes=list(scopes),
                    resource=pending.resource,
                    daily_credit_limit=body.daily_credit_limit,
                    expires_at=now + self.config.grant_lifetime,
                    created_at=now,
                    updated_at=now,
                )
                await store.add_grant(grant)
            else:
                grant.scopes = list(scopes)
                grant.resource = pending.resource
                grant.daily_credit_limit = body.daily_credit_limit
                grant.expires_at = now + self.config.grant_lifetime
                grant.updated_at = now
                await store.revoke_grant_tokens(grant.id, now)
                await self.deps.cache.forget_grant(grant.id)
            await store.touch_client(client.id, now)
            code = random_token()
            issued = IssuedCode(
                client_pk=client.id,
                redirect_uri=pending.redirect_uri,
                code_challenge=pending.code_challenge,
                resource=pending.resource,
                scopes=list(scopes),
                user_id=user_id,
                grant_id=grant.id,
            )
            await self.deps.redis.set(self.code_key(code), issued.model_dump_json(), ttl=AUTHORIZATION_CODE_TTL)
            await self.audit(
                session,
                "integrations.grant.approved",
                user_id=user_id,
                target=("mcp_grant", grant.id),
                context=context,
                metadata={
                    "client": str(client.id),
                    "scopes": list(scopes),
                    "dailyCreditLimit": body.daily_credit_limit,
                },
            )
        return ConsentRedirectView(
            redirect_url=self.redirect_url(pending.redirect_uri, {"code": code, "state": pending.state})
        )

    async def deny(self, user_id: UUID, request_id: str, context: AuditContext | None = None) -> ConsentRedirectView:
        pending = await self.take_pending(user_id, request_id)
        async with self.deps.transaction() as session:
            await self.audit(
                session,
                "integrations.grant.denied",
                user_id=user_id,
                target=("mcp_client", pending.client_pk),
                context=context,
            )
        return ConsentRedirectView(
            redirect_url=self.redirect_url(pending.redirect_uri, {"error": "access_denied", "state": pending.state})
        )

    async def authenticate_client(self, credentials: ClientCredentials) -> McpClient:
        client_id = credentials.client_id
        if not client_id or len(client_id) > MAX_CLIENT_ID_LENGTH:
            raise InvalidClientError
        async with self.deps.transaction() as session:
            client = await self.store(session).client_by_client_id(client_id)
        if client is None or client.blocked_at is not None:
            raise InvalidClientError
        if client.token_endpoint_auth_method == PRIVATE_KEY_JWT:
            if credentials.method != "jwt" or credentials.assertion is None:
                raise InvalidClientError
            await self.deps.assertions.verify(client, credentials.assertion)
            return client
        if credentials.method == "jwt":
            raise InvalidClientError
        if client.token_endpoint_auth_method == PUBLIC_CLIENT:
            if credentials.method != "none" or credentials.client_secret is not None:
                raise InvalidClientError
            return client
        secret = credentials.client_secret
        if (
            credentials.method == "none"
            or secret is None
            or len(secret) > MAX_SECRET_LENGTH
            or client.client_secret_hash is None
            or not hmac.compare_digest(token_hash(secret), client.client_secret_hash)
        ):
            raise InvalidClientError
        return client

    async def token(self, form: Mapping[str, str], credentials: ClientCredentials) -> TokenResponse:
        grant_type = form.get("grant_type")
        if not grant_type:
            raise protocol_error("invalid_request", "grant_type is required")
        if grant_type not in GRANT_TYPES:
            raise protocol_error("unsupported_grant_type", "only authorization_code and refresh_token are supported")
        client = await self.authenticate_client(credentials)
        if grant_type not in client.grant_types:
            raise protocol_error("unauthorized_client", "the client may not use this grant type")
        if grant_type == "authorization_code":
            return await self.exchange_code(client, form)
        return await self.refresh(client, form)

    async def exchange_code(self, client: McpClient, form: Mapping[str, str]) -> TokenResponse:
        code = form.get("code")
        if not code or len(code) > MAX_OPAQUE_TOKEN_LENGTH:
            raise protocol_error("invalid_request", "code is required")
        resource = form.get("resource")
        if resource is None:
            raise protocol_error("invalid_request", "resource is required")
        raw = await self.deps.redis.take(self.code_key(code))
        if raw is None:
            await self.code_replayed(code)
            raise protocol_error("invalid_grant", "the authorization code is invalid or was already used")
        issued = IssuedCode.model_validate_json(raw)
        await self.deps.redis.set(self.used_code_key(code), str(issued.grant_id), ttl=USED_CODE_TTL)
        if issued.client_pk != client.id or form.get("redirect_uri") != issued.redirect_uri:
            raise protocol_error("invalid_grant", "the authorization code was issued to another client or redirect")
        if not verifier_matches(form.get("code_verifier"), issued.code_challenge):
            raise protocol_error("invalid_grant", "PKCE verification failed")
        if not same_resource(resource, issued.resource):
            raise protocol_error("invalid_target", "resource does not match the authorization request")
        now = self.deps.clock.now()
        async with self.deps.transaction() as session:
            store = self.store(session)
            grant = await store.grant(issued.grant_id, lock=True)
            if (
                grant is None
                or grant.revoked_at is not None
                or grant.expires_at <= now
                or grant.user_id != issued.user_id
                or await store.user_status(grant.user_id) != ACTIVE_USER
            ):
                raise protocol_error("invalid_grant", "the authorization is no longer valid")
            ceiling = client_ceiling(client)
            scopes = [scope for scope in issued.scopes if scope in grant.scopes and scope in ceiling]
            if not scopes:
                raise protocol_error("invalid_grant", "the authorization is no longer valid")
            refresh = await self.new_refresh_token(store, grant, None, now)
            grant.last_used_at = now
            await store.touch_client(client.id, now)
            access = self.deps.tokens.issue(grant.user_id, client.client_id, scopes, grant.id)
        return TokenResponse(
            access_token=access.token, expires_in=access.expires_in, refresh_token=refresh, scope=scope_string(scopes)
        )

    async def code_replayed(self, code: str) -> None:
        used = await self.deps.redis.get(self.used_code_key(code))
        if used is None:
            return
        grant_id = UUID(used.decode())
        async with self.deps.transaction() as session:
            store = self.store(session)
            if await revoke_grant(
                self.deps.cache, store, grant_id, RevokeReason.REUSE_DETECTED.value, self.deps.clock.now()
            ):
                await self.audit(session, "integrations.code.replayed", user_id=None, target=("mcp_grant", grant_id))

    async def new_refresh_token(
        self, store: IntegrationsStore, grant: McpGrant, parent: McpRefreshToken | None, now: datetime
    ) -> str:
        token = random_token()
        await store.add_refresh_token(
            McpRefreshToken(
                id=new_id(),
                grant_id=grant.id,
                token_hash=token_hash(token),
                parent_id=parent.id if parent is not None else None,
                idle_expires_at=min(now + self.config.refresh_idle, grant.expires_at),
                absolute_expires_at=grant.expires_at,
                created_at=now,
                updated_at=now,
            )
        )
        return token

    @staticmethod
    def refresh_scopes(form: Mapping[str, str], grant: McpGrant, ceiling: frozenset[str]) -> list[str] | None:
        requested = form.get("scope")
        if requested is None or not requested.strip():
            return [scope for scope in grant.scopes if scope in ceiling]
        try:
            wanted = parse_scope_parameter(requested)
        except UnknownScopeError:
            return None
        if not set(wanted) <= set(grant.scopes) & ceiling:
            return None
        return list(wanted)

    async def refresh(self, client: McpClient, form: Mapping[str, str]) -> TokenResponse:
        token = form.get("refresh_token")
        if not token or len(token) > MAX_OPAQUE_TOKEN_LENGTH:
            raise protocol_error("invalid_request", "refresh_token is required")
        resource = form.get("resource")
        if resource is None and self.config.require_resource_on_refresh:
            raise protocol_error("invalid_request", "resource is required")
        if resource is not None and not same_resource(resource, self.config.resource_url):
            raise protocol_error("invalid_target", "resource must be the Motionile MCP server")
        digest = token_hash(token)
        now = self.deps.clock.now()
        outcome: TokenResponse | OAuthProtocolError
        async with self.deps.transaction() as session:
            store = self.store(session)
            found = await store.refresh_token(digest)
            grant = await store.grant(found.grant_id, lock=True) if found is not None else None
            row = await store.refresh_token(digest, lock=True) if grant is not None else None
            if row is None or grant is None or grant.client_id != client.id:
                outcome = protocol_error("invalid_grant", "the refresh token is invalid")
            else:
                outcome = await self.refresh_problem(session, store, row, grant, now) or await self.rotate(
                    store=store, client=client, row=row, grant=grant, form=form, now=now
                )
        if isinstance(outcome, OAuthProtocolError):
            raise outcome
        return outcome

    async def refresh_problem(
        self, session: AsyncSession, store: IntegrationsStore, row: McpRefreshToken, grant: McpGrant, now: datetime
    ) -> OAuthProtocolError | None:
        if row.revoked_at is not None or grant.revoked_at is not None:
            return protocol_error("invalid_grant", "the refresh token was revoked")
        if row.rotated_at is not None:
            if now - row.rotated_at > REFRESH_GRACE:
                await revoke_grant(self.deps.cache, store, grant.id, RevokeReason.REUSE_DETECTED.value, now)
                await self.audit(
                    session, "integrations.refresh.reused", user_id=grant.user_id, target=("mcp_grant", grant.id)
                )
            return protocol_error("invalid_grant", "the refresh token was already used")
        if row.idle_expires_at <= now or row.absolute_expires_at <= now or grant.expires_at <= now:
            return protocol_error("invalid_grant", "the refresh token has expired")
        if await store.user_status(grant.user_id) != ACTIVE_USER:
            return protocol_error("invalid_grant", "the authorization is no longer valid")
        return None

    async def rotate(  # noqa: PLR0913
        self,
        *,
        store: IntegrationsStore,
        client: McpClient,
        row: McpRefreshToken,
        grant: McpGrant,
        form: Mapping[str, str],
        now: datetime,
    ) -> TokenResponse | OAuthProtocolError:
        scopes = self.refresh_scopes(form, grant, client_ceiling(client))
        if scopes is None:
            return protocol_error("invalid_scope", "scope exceeds the authorization")
        if not scopes:
            return protocol_error("invalid_grant", "the authorization no longer covers any scope")
        row.rotated_at = now
        row.updated_at = now
        refresh = await self.new_refresh_token(store, grant, row, now)
        grant.last_used_at = now
        await store.touch_client(client.id, now)
        access = self.deps.tokens.issue(grant.user_id, client.client_id, scopes, grant.id)
        return TokenResponse(
            access_token=access.token, expires_in=access.expires_in, refresh_token=refresh, scope=scope_string(scopes)
        )

    async def revoke(self, form: Mapping[str, str], credentials: ClientCredentials) -> None:
        client = await self.authenticate_client(credentials)
        token = form.get("token")
        if not token:
            raise protocol_error("invalid_request", "token is required")
        if len(token) > MAX_REVOCATION_TOKEN_LENGTH:
            return
        if token.count(".") == 2:  # noqa: PLR2004
            await self.revoke_access_token(client, token)
            return
        await self.revoke_refresh_token(client, token)

    async def revoke_access_token(self, client: McpClient, token: str) -> None:
        try:
            claims = self.deps.tokens.decode(token, allow_expired=True)
        except InvalidTokenError:
            return
        if claims.client_id != client.client_id:
            return
        expires = datetime.fromtimestamp(claims.exp, tz=self.deps.clock.now().tzinfo)
        await self.deps.cache.deny_token(claims.token_id, expires - self.deps.clock.now())

    async def revoke_refresh_token(self, client: McpClient, token: str) -> None:
        if len(token) > MAX_OPAQUE_TOKEN_LENGTH:
            return
        async with self.deps.transaction() as session:
            store = self.store(session)
            row = await store.refresh_token(token_hash(token))
            grant = await store.grant(row.grant_id, lock=True) if row is not None else None
            if grant is None or grant.client_id != client.id:
                return
            if await revoke_grant(self.deps.cache, store, grant.id, RevokeReason.CLIENT.value, self.deps.clock.now()):
                await self.audit(
                    session, "integrations.grant.revoked_by_client", user_id=None, target=("mcp_grant", grant.id)
                )

    async def register(self, payload: object, ip: str | None) -> ClientRegistrationResponse:
        try:
            description = describe_registration(payload)
        except RegistrationMetadataError as error:
            raise OAuthProtocolError(error.error, error.description) from error
        now = self.deps.clock.now()
        secret = random_token() if description.token_endpoint_auth_method in CLIENT_AUTH_HEADER_METHODS else None
        client = McpClient(
            id=new_id(),
            client_id=random_token(),
            registration_type="dynamic",
            token_endpoint_auth_method=description.token_endpoint_auth_method,
            client_secret_hash=token_hash(secret) if secret is not None else None,
            is_verified=False,
            registration_ip=ip,
            created_at=now,
            updated_at=now,
            **self.description_fields(description),
        )
        async with self.deps.transaction() as session:
            await self.store(session).add_client(client)
            await self.audit(session, "integrations.client.registered", user_id=None, target=("mcp_client", client.id))
        application_type = description.metadata.get("application_type")
        return ClientRegistrationResponse(
            client_id=client.client_id,
            client_secret=secret,
            client_id_issued_at=int(now.timestamp()),
            client_secret_expires_at=0 if secret is not None else None,
            client_name=description.name,
            redirect_uris=list(description.redirect_uris),
            grant_types=list(description.grant_types),
            response_types=["code"],
            token_endpoint_auth_method=description.token_endpoint_auth_method,
            client_uri=description.client_uri,
            logo_uri=description.logo_uri,
            software_id=description.software_id,
            software_version=description.software_version,
            application_type=application_type if isinstance(application_type, str) else None,
        )
