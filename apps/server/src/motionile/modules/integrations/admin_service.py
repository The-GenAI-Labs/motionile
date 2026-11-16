from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.db import after_commit
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.core.security.reauthentication import RecentAuthentications
from motionile.core.security.tokens import random_token, token_hash
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.integrations.client_metadata import (
    PUBLIC_CLIENT,
    RegistrationMetadataError,
    describe_registration,
)
from motionile.modules.integrations.deps import IntegrationsDeps
from motionile.modules.integrations.domain import RevokeReason
from motionile.modules.integrations.exceptions import (
    ClientNotFoundError,
    ClientStateConflictError,
    RedirectUriInvalidError,
)
from motionile.modules.integrations.models import McpClient, McpGrant
from motionile.modules.integrations.ports import ClientFilter, IntegrationsStore
from motionile.modules.integrations.revocation import revoke_client, revoke_grant
from motionile.modules.integrations.schemas import (
    AdminClientQuery,
    AdminClientView,
    ClientBlockRequest,
    ClientScopesRequest,
    ClientScopesView,
    ManualClientCreatedView,
    ManualClientCreateRequest,
)
from motionile.modules.integrations.scopes import canonical_scopes, ceiling_of
from motionile.modules.integrations.service import Page
from motionile.modules.integrations.views import admin_client_view


class IntegrationsAdminService:
    def __init__(self, deps: IntegrationsDeps) -> None:
        self.deps = deps

    def store(self, session: AsyncSession) -> IntegrationsStore:
        return self.deps.store_factory(session)

    async def audit(  # noqa: PLR0913
        self,
        session: AsyncSession,
        action: str,
        *,
        actor_id: UUID,
        client_pk: UUID,
        context: AuditContext | None,
        metadata: dict[str, object] | None = None,
    ) -> None:
        await self.deps.audit(
            session,
            AuditEvent(
                action=action,
                actor_type=ActorType.ADMIN,
                actor_user_id=actor_id,
                target_type="mcp_client",
                target_id=str(client_pk),
                metadata=dict(metadata or {}),
            ),
            context,
        )

    async def clients(self, query: AdminClientQuery, cursor: Cursor | None) -> Page[AdminClientView]:
        filters = ClientFilter(
            query=query.query,
            registration_type=query.registration_type,
            verified=query.verified,
            blocked=query.blocked,
        )
        async with self.deps.transaction() as session:
            rows = await self.store(session).client_page(filters, cursor, query.limit)
        items = [admin_client_view(row.client, row.live_grants) for row in rows[: query.limit]]
        if len(rows) <= query.limit:
            return Page(items=items)
        last = rows[query.limit - 1].client
        return Page(items=items, next_cursor=Cursor(last.created_at, last.id))

    async def locked_client(self, store: IntegrationsStore, client_pk: UUID) -> McpClient:
        client = await store.client(client_pk, lock=True)
        if client is None:
            raise ClientNotFoundError
        return client

    async def view(self, store: IntegrationsStore, client: McpClient) -> AdminClientView:
        counts = await store.live_grant_counts([client.id])
        return admin_client_view(client, counts.get(client.id, 0))

    async def client(self, client_pk: UUID) -> AdminClientView:
        async with self.deps.transaction() as session:
            store = self.store(session)
            client = await store.client(client_pk)
            if client is None:
                raise ClientNotFoundError
            return await self.view(store, client)

    async def set_allowed_scopes(
        self,
        actor_id: UUID,
        client_pk: UUID,
        body: ClientScopesRequest,
        context: AuditContext | None = None,
        *,
        family_id: UUID | None,
    ) -> ClientScopesView:
        await RecentAuthentications(self.deps.redis, self.deps.clock).require_family(family_id)
        wanted = list(canonical_scopes(body.allowed_scopes)) if body.allowed_scopes is not None else None
        now = self.deps.clock.now()
        async with self.deps.transaction() as session:
            store = self.store(session)
            client = await self.locked_client(store, client_pk)
            previous = list(client.allowed_scopes) if client.allowed_scopes is not None else None
            if previous == wanted:
                raise ClientStateConflictError
            client.allowed_scopes = wanted
            client.updated_at = now
            narrowed, revoked = await self.cap_grants(session, store, client, now)
            await self.audit(
                session,
                "integrations.client.scopes_changed",
                actor_id=actor_id,
                client_pk=client.id,
                context=context,
                metadata={
                    "previousScopes": previous,
                    "allowedScopes": wanted,
                    "reason": body.reason,
                    "narrowedGrants": len(narrowed),
                    "revokedGrants": len(revoked),
                },
            )
            view = await self.view(store, client)
        return ClientScopesView(client=view, narrowed_grants=len(narrowed), revoked_grants=len(revoked))

    async def cap_grants(
        self, session: AsyncSession, store: IntegrationsStore, client: McpClient, now: datetime
    ) -> tuple[list[UUID], list[UUID]]:
        ceiling = ceiling_of(client.allowed_scopes)
        narrowed: list[UUID] = []
        revoked: list[UUID] = []
        for grant in await store.live_client_grants(client.id, lock=True):
            kept = [scope for scope in grant.scopes if scope in ceiling]
            if kept == list(grant.scopes):
                continue
            if kept:
                await self.narrow(grant, kept, now)
                narrowed.append(grant.id)
            else:
                await revoke_grant(self.deps.cache, store, grant.id, RevokeReason.SCOPE_CEILING.value, now)
                revoked.append(grant.id)
        cache = self.deps.cache

        async def forget_after_commit() -> None:
            for grant_id in narrowed:
                await cache.forget_grant(grant_id)

        after_commit(session, forget_after_commit)
        return narrowed, revoked

    async def narrow(self, grant: McpGrant, kept: list[str], now: datetime) -> None:
        grant.scopes = kept
        grant.updated_at = now
        await self.deps.cache.forget_grant(grant.id)

    async def block(
        self, actor_id: UUID, client_pk: UUID, body: ClientBlockRequest, context: AuditContext | None = None
    ) -> AdminClientView:
        now = self.deps.clock.now()
        async with self.deps.transaction() as session:
            store = self.store(session)
            client = await self.locked_client(store, client_pk)
            if client.blocked_at is not None:
                raise ClientStateConflictError
            client.blocked_at = now
            client.blocked_by = actor_id
            client.block_reason = body.reason
            client.updated_at = now
            revoked = await revoke_client(self.deps.cache, store, client.id, RevokeReason.CLIENT_BLOCKED.value, now)
            await self.audit(
                session,
                "integrations.client.blocked",
                actor_id=actor_id,
                client_pk=client.id,
                context=context,
                metadata={"revokedGrants": len(revoked)},
            )
            return await self.view(store, client)

    async def unblock(self, actor_id: UUID, client_pk: UUID, context: AuditContext | None = None) -> AdminClientView:
        async with self.deps.transaction() as session:
            store = self.store(session)
            client = await self.locked_client(store, client_pk)
            if client.blocked_at is None:
                raise ClientStateConflictError
            client.blocked_at = None
            client.blocked_by = None
            client.block_reason = None
            client.updated_at = self.deps.clock.now()
            await self.audit(
                session, "integrations.client.unblocked", actor_id=actor_id, client_pk=client.id, context=context
            )
            return await self.view(store, client)

    async def set_verified(
        self, actor_id: UUID, client_pk: UUID, context: AuditContext | None = None, *, verified: bool
    ) -> AdminClientView:
        async with self.deps.transaction() as session:
            store = self.store(session)
            client = await self.locked_client(store, client_pk)
            if client.is_verified is verified:
                raise ClientStateConflictError
            client.is_verified = verified
            client.updated_at = self.deps.clock.now()
            action = "integrations.client.verified" if verified else "integrations.client.unverified"
            await self.audit(session, action, actor_id=actor_id, client_pk=client.id, context=context)
            return await self.view(store, client)

    async def create_manual(
        self, actor_id: UUID, body: ManualClientCreateRequest, context: AuditContext | None = None
    ) -> ManualClientCreatedView:
        try:
            description = describe_registration(
                {
                    "client_name": body.name,
                    "redirect_uris": body.redirect_uris,
                    "token_endpoint_auth_method": body.token_endpoint_auth_method,
                    "client_uri": body.client_uri,
                    "logo_uri": body.logo_uri,
                }
            )
        except RegistrationMetadataError as error:
            raise RedirectUriInvalidError(error.description) from error
        now = self.deps.clock.now()
        secret = random_token() if description.token_endpoint_auth_method != PUBLIC_CLIENT else None
        client = McpClient(
            id=new_id(),
            client_id=random_token(),
            registration_type="manual",
            name=description.name,
            redirect_uris=list(description.redirect_uris),
            grant_types=list(description.grant_types),
            token_endpoint_auth_method=description.token_endpoint_auth_method,
            client_secret_hash=token_hash(secret) if secret is not None else None,
            client_uri=description.client_uri,
            logo_uri=description.logo_uri,
            metadata_={},
            allowed_scopes=list(canonical_scopes(body.allowed_scopes)) if body.allowed_scopes is not None else None,
            is_verified=body.verified,
            created_by=actor_id,
            created_at=now,
            updated_at=now,
        )
        async with self.deps.transaction() as session:
            await self.store(session).add_client(client)
            await self.audit(
                session, "integrations.client.created", actor_id=actor_id, client_pk=client.id, context=context
            )
        return ManualClientCreatedView(client=admin_client_view(client, 0), client_secret=secret)
