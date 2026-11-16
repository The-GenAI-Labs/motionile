from datetime import datetime
from uuid import UUID

from sqlalchemy import Select, and_, delete, func, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.dml import ReturningDelete

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.modules.integrations.domain import UsageStatus
from motionile.modules.integrations.models import ApiKey, IntegrationUsage, McpClient, McpGrant, McpRefreshToken
from motionile.modules.integrations.ports import (
    ApiKeyRecord,
    ClientFilter,
    ClientRow,
    GrantRecord,
    RetentionCutoffs,
    RetentionResult,
    UsageReservation,
)
from motionile.modules.users import User

FRESH_ROWS = {"populate_existing": True}


def locked[*RowT](statement: Select[*RowT], lock: bool) -> Select[*RowT]:
    return statement.with_for_update().execution_options(**FRESH_ROWS) if lock else statement


class SqlIntegrationsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def client_by_client_id(self, client_id: str, *, lock: bool = False) -> McpClient | None:
        return await self.session.scalar(locked(select(McpClient).where(McpClient.client_id == client_id), lock))

    async def client(self, client_pk: UUID, *, lock: bool = False) -> McpClient | None:
        return await self.session.scalar(locked(select(McpClient).where(McpClient.id == client_pk), lock))

    async def add_client(self, client: McpClient) -> None:
        self.session.add(client)
        await self.session.flush()

    async def client_page(self, filters: ClientFilter, cursor: Cursor | None, limit: int) -> list[ClientRow]:
        statement = select(McpClient)
        if filters.query:
            statement = statement.where(
                or_(
                    McpClient.name.icontains(filters.query, autoescape=True),
                    McpClient.client_id.icontains(filters.query, autoescape=True),
                )
            )
        if filters.registration_type is not None:
            statement = statement.where(McpClient.registration_type == filters.registration_type)
        if filters.verified is not None:
            statement = statement.where(McpClient.is_verified.is_(filters.verified))
        if filters.blocked is not None:
            statement = statement.where(
                McpClient.blocked_at.is_not(None) if filters.blocked else McpClient.blocked_at.is_(None)
            )
        if cursor is not None:
            statement = statement.where(tuple_(McpClient.created_at, McpClient.id) < (cursor.created_at, cursor.id))
        statement = statement.order_by(McpClient.created_at.desc(), McpClient.id.desc()).limit(limit + 1)
        clients = list(await self.session.scalars(statement))
        counts = await self.live_grant_counts([client.id for client in clients])
        return [ClientRow(client=client, live_grants=counts.get(client.id, 0)) for client in clients]

    async def live_grant_counts(self, client_pks: list[UUID]) -> dict[UUID, int]:
        if not client_pks:
            return {}
        rows = await self.session.execute(
            select(McpGrant.client_id, func.count())
            .where(McpGrant.client_id.in_(client_pks), McpGrant.revoked_at.is_(None))
            .group_by(McpGrant.client_id)
        )
        return {client_pk: int(count) for client_pk, count in rows}

    async def grant(self, grant_id: UUID, *, lock: bool = False) -> McpGrant | None:
        return await self.session.scalar(locked(select(McpGrant).where(McpGrant.id == grant_id), lock))

    async def owned_grant(self, user_id: UUID, grant_id: UUID, *, lock: bool = False) -> McpGrant | None:
        return await self.session.scalar(
            locked(select(McpGrant).where(McpGrant.id == grant_id, McpGrant.user_id == user_id), lock)
        )

    async def live_grant(self, user_id: UUID, client_pk: UUID, *, lock: bool = False) -> McpGrant | None:
        return await self.session.scalar(
            locked(
                select(McpGrant).where(
                    McpGrant.user_id == user_id, McpGrant.client_id == client_pk, McpGrant.revoked_at.is_(None)
                ),
                lock,
            )
        )

    async def grant_record(self, grant_id: UUID) -> GrantRecord | None:
        row = (
            await self.session.execute(
                select(McpGrant, McpClient, User.status)
                .join(McpClient, McpClient.id == McpGrant.client_id)
                .join(User, User.id == McpGrant.user_id)
                .where(McpGrant.id == grant_id)
            )
        ).first()
        if row is None:
            return None
        grant, client, status = row
        return GrantRecord(grant=grant, client=client, user_status=status)

    async def grant_page(
        self, user_id: UUID, now: datetime, cursor: Cursor | None, limit: int
    ) -> list[tuple[McpGrant, McpClient]]:
        statement = (
            select(McpGrant, McpClient)
            .join(McpClient, McpClient.id == McpGrant.client_id)
            .where(McpGrant.user_id == user_id, McpGrant.revoked_at.is_(None), McpGrant.expires_at > now)
        )
        if cursor is not None:
            statement = statement.where(tuple_(McpGrant.created_at, McpGrant.id) < (cursor.created_at, cursor.id))
        statement = statement.order_by(McpGrant.created_at.desc(), McpGrant.id.desc()).limit(limit + 1)
        return list((await self.session.execute(statement)).all())

    async def live_grant_count(self, user_id: UUID, now: datetime) -> int:
        count = await self.session.scalar(
            select(func.count())
            .select_from(McpGrant)
            .where(McpGrant.user_id == user_id, McpGrant.revoked_at.is_(None), McpGrant.expires_at > now)
        )
        return int(count or 0)

    async def live_client_grants(self, client_pk: UUID, *, lock: bool = False) -> list[McpGrant]:
        statement = (
            select(McpGrant)
            .where(McpGrant.client_id == client_pk, McpGrant.revoked_at.is_(None))
            .order_by(McpGrant.created_at, McpGrant.id)
        )
        return list(await self.session.scalars(locked(statement, lock)))

    async def add_grant(self, grant: McpGrant) -> None:
        self.session.add(grant)
        await self.session.flush()

    async def revoke_grant(self, grant_id: UUID, reason: str, now: datetime) -> bool:
        revoked = await self.session.scalar(
            update(McpGrant)
            .where(McpGrant.id == grant_id, McpGrant.revoked_at.is_(None))
            .values(revoked_at=now, revoke_reason=reason)
            .returning(McpGrant.id)
        )
        await self.revoke_grant_tokens(grant_id, now)
        return revoked is not None

    async def revoke_client_grants(self, client_pk: UUID, reason: str, now: datetime) -> list[UUID]:
        revoked = list(
            await self.session.scalars(
                update(McpGrant)
                .where(McpGrant.client_id == client_pk, McpGrant.revoked_at.is_(None))
                .values(revoked_at=now, revoke_reason=reason)
                .returning(McpGrant.id)
            )
        )
        await self.revoke_tokens_of(revoked, now)
        return revoked

    async def revoke_user_grants(self, user_id: UUID, reason: str, now: datetime) -> list[UUID]:
        revoked = list(
            await self.session.scalars(
                update(McpGrant)
                .where(McpGrant.user_id == user_id, McpGrant.revoked_at.is_(None))
                .values(revoked_at=now, revoke_reason=reason)
                .returning(McpGrant.id)
            )
        )
        await self.revoke_tokens_of(revoked, now)
        return revoked

    async def revoke_tokens_of(self, grant_ids: list[UUID], now: datetime) -> None:
        if grant_ids:
            await self.session.execute(
                update(McpRefreshToken)
                .where(McpRefreshToken.grant_id.in_(grant_ids), McpRefreshToken.revoked_at.is_(None))
                .values(revoked_at=now)
            )

    async def revoke_grant_tokens(self, grant_id: UUID, now: datetime) -> None:
        await self.revoke_tokens_of([grant_id], now)

    async def refresh_token(self, digest: bytes, *, lock: bool = False) -> McpRefreshToken | None:
        return await self.session.scalar(
            locked(select(McpRefreshToken).where(McpRefreshToken.token_hash == digest), lock)
        )

    async def add_refresh_token(self, token: McpRefreshToken) -> None:
        self.session.add(token)
        await self.session.flush()

    async def api_key_record(self, digest: bytes) -> ApiKeyRecord | None:
        row = (
            await self.session.execute(
                select(ApiKey, User.status).join(User, User.id == ApiKey.user_id).where(ApiKey.key_hash == digest)
            )
        ).first()
        if row is None:
            return None
        key, status = row
        return ApiKeyRecord(key=key, user_status=status)

    async def owned_api_key(self, user_id: UUID, key_id: UUID, *, lock: bool = False) -> ApiKey | None:
        return await self.session.scalar(
            locked(select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user_id), lock)
        )

    async def api_key(self, key_id: UUID, *, lock: bool = False) -> ApiKey | None:
        return await self.session.scalar(locked(select(ApiKey).where(ApiKey.id == key_id), lock))

    async def api_key_page(self, user_id: UUID, cursor: Cursor | None, limit: int) -> list[ApiKey]:
        statement = select(ApiKey).where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))
        if cursor is not None:
            statement = statement.where(tuple_(ApiKey.created_at, ApiKey.id) < (cursor.created_at, cursor.id))
        statement = statement.order_by(ApiKey.created_at.desc(), ApiKey.id.desc()).limit(limit + 1)
        return list(await self.session.scalars(statement))

    async def live_api_key_count(self, user_id: UUID, now: datetime) -> int:
        count = await self.session.scalar(
            select(func.count())
            .select_from(ApiKey)
            .where(
                ApiKey.user_id == user_id,
                ApiKey.revoked_at.is_(None),
                or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now),
            )
        )
        return int(count or 0)

    async def add_api_key(self, key: ApiKey) -> None:
        self.session.add(key)
        await self.session.flush()

    async def revoke_api_key(self, key_id: UUID, now: datetime) -> bool:
        revoked = await self.session.scalar(
            update(ApiKey)
            .where(ApiKey.id == key_id, ApiKey.revoked_at.is_(None))
            .values(revoked_at=now)
            .returning(ApiKey.id)
        )
        return revoked is not None

    async def revoke_user_api_keys(self, user_id: UUID, now: datetime) -> list[bytes]:
        return list(
            await self.session.scalars(
                update(ApiKey)
                .where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))
                .values(revoked_at=now)
                .returning(ApiKey.key_hash)
            )
        )

    async def touch_grant(self, grant_id: UUID, now: datetime) -> None:
        await self.session.execute(update(McpGrant).where(McpGrant.id == grant_id).values(last_used_at=now))

    async def touch_client(self, client_pk: UUID, now: datetime) -> None:
        await self.session.execute(update(McpClient).where(McpClient.id == client_pk).values(last_used_at=now))

    async def touch_api_key(self, key_id: UUID, now: datetime) -> None:
        await self.session.execute(update(ApiKey).where(ApiKey.id == key_id).values(last_used_at=now))

    async def user_status(self, user_id: UUID) -> str | None:
        return await self.session.scalar(select(User.status).where(User.id == user_id))

    async def spent_since(
        self,
        *,
        grant_id: UUID | None,
        api_key_id: UUID | None,
        since: datetime,
        exclude: tuple[str, UUID] | None,
    ) -> int:
        owner = (
            IntegrationUsage.mcp_grant_id == grant_id
            if grant_id is not None
            else IntegrationUsage.api_key_id == api_key_id
        )
        amount = func.coalesce(
            func.sum(
                func.coalesce(
                    IntegrationUsage.charged,
                    IntegrationUsage.credits,
                )
            ),
            0,
        )
        statement = select(amount).where(
            owner,
            IntegrationUsage.created_at > since,
            IntegrationUsage.status.in_((UsageStatus.RESERVED.value, UsageStatus.COMMITTED.value)),
        )
        if exclude is not None:
            reference_type, reference_id = exclude
            statement = statement.where(
                ~and_(IntegrationUsage.reference_type == reference_type, IntegrationUsage.reference_id == reference_id)
            )
        return int(await self.session.scalar(statement) or 0)

    async def reserve_usage(self, reservation: UsageReservation) -> None:
        statement = insert(IntegrationUsage).values(
            id=new_id(),
            user_id=reservation.user_id,
            mcp_grant_id=reservation.grant_id,
            api_key_id=reservation.api_key_id,
            tool=reservation.tool,
            reference_type=reservation.reference_type,
            reference_id=reservation.reference_id,
            credits=reservation.credits,
            status=UsageStatus.RESERVED.value,
            charged=None,
            created_at=reservation.now,
            updated_at=reservation.now,
        )
        await self.session.execute(
            statement.on_conflict_do_update(
                constraint="uq_integration_usage_reference_type_reference_id",
                set_={
                    "tool": statement.excluded.tool,
                    "credits": statement.excluded.credits,
                    "status": UsageStatus.RESERVED.value,
                    "charged": None,
                    "mcp_grant_id": statement.excluded.mcp_grant_id,
                    "api_key_id": statement.excluded.api_key_id,
                    "created_at": statement.excluded.created_at,
                    "updated_at": statement.excluded.updated_at,
                },
                where=IntegrationUsage.status != UsageStatus.COMMITTED.value,
            )
        )

    async def usage(self, reference_type: str, reference_id: UUID) -> IntegrationUsage | None:
        return await self.session.scalar(
            select(IntegrationUsage).where(
                IntegrationUsage.reference_type == reference_type, IntegrationUsage.reference_id == reference_id
            )
        )

    async def settle_usage(
        self, reference_type: str, reference_id: UUID, *, charged: int | None, released: bool
    ) -> bool:
        target = (
            {"status": UsageStatus.RELEASED.value, "charged": None}
            if released
            else {
                "status": UsageStatus.COMMITTED.value,
                "charged": func.least(func.greatest(charged or 0, 0), IntegrationUsage.credits),
            }
        )
        settled = await self.session.scalar(
            update(IntegrationUsage)
            .where(
                IntegrationUsage.reference_type == reference_type,
                IntegrationUsage.reference_id == reference_id,
                IntegrationUsage.status == UsageStatus.RESERVED.value,
            )
            .values(**target)
            .returning(IntegrationUsage.id)
        )
        return settled is not None

    async def reduce_usage(self, reference_type: str, reference_id: UUID, *, by: int) -> None:
        await self.session.execute(
            update(IntegrationUsage)
            .where(
                IntegrationUsage.reference_type == reference_type,
                IntegrationUsage.reference_id == reference_id,
                IntegrationUsage.status == UsageStatus.COMMITTED.value,
            )
            .values(charged=func.greatest(func.coalesce(IntegrationUsage.charged, 0) - max(by, 0), 0))
        )

    async def user_grants(self, user_id: UUID) -> list[tuple[McpGrant, McpClient]]:
        rows = await self.session.execute(
            select(McpGrant, McpClient)
            .join(McpClient, McpClient.id == McpGrant.client_id)
            .where(McpGrant.user_id == user_id)
            .order_by(McpGrant.created_at, McpGrant.id)
        )
        return list(rows.all())

    async def user_api_keys(self, user_id: UUID) -> list[ApiKey]:
        return list(
            await self.session.scalars(
                select(ApiKey).where(ApiKey.user_id == user_id).order_by(ApiKey.created_at, ApiKey.id)
            )
        )

    async def delete_user_data(self, user_id: UUID) -> None:
        await self.session.execute(delete(IntegrationUsage).where(IntegrationUsage.user_id == user_id))
        await self.session.execute(delete(McpGrant).where(McpGrant.user_id == user_id))
        await self.session.execute(delete(ApiKey).where(ApiKey.user_id == user_id))

    async def purge(self, cutoffs: RetentionCutoffs) -> RetentionResult:
        usage = await self.deleted(
            delete(IntegrationUsage).where(IntegrationUsage.created_at < cutoffs.usage).returning(IntegrationUsage.id)
        )
        refresh_tokens = await self.deleted(
            delete(McpRefreshToken)
            .where(McpRefreshToken.absolute_expires_at < cutoffs.refresh_tokens)
            .returning(McpRefreshToken.id)
        )
        grants = await self.deleted(
            delete(McpGrant)
            .where(or_(McpGrant.revoked_at < cutoffs.grants, McpGrant.expires_at < cutoffs.grants))
            .returning(McpGrant.id)
        )
        api_keys = await self.deleted(
            delete(ApiKey)
            .where(or_(ApiKey.revoked_at < cutoffs.api_keys, ApiKey.expires_at < cutoffs.api_keys))
            .returning(ApiKey.id)
        )
        has_grant = select(McpGrant.id).where(McpGrant.client_id == McpClient.id).exists()
        dynamic_clients = await self.deleted(
            delete(McpClient)
            .where(
                McpClient.registration_type == "dynamic",
                McpClient.blocked_at.is_(None),
                ~has_grant,
                func.coalesce(McpClient.last_used_at, McpClient.created_at) < cutoffs.dynamic_clients,
            )
            .returning(McpClient.id)
        )
        return RetentionResult(
            refresh_tokens=refresh_tokens,
            grants=grants,
            api_keys=api_keys,
            dynamic_clients=dynamic_clients,
            usage=usage,
        )

    async def deleted(self, statement: ReturningDelete[UUID]) -> int:
        return len(list(await self.session.scalars(statement)))
