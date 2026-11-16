import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.core.security.jwt import AccessTokens
from motionile.core.security.reauthentication import RecentAuthentications
from motionile.modules.audit import ActorType, AuditContext, AuditEvent, record
from motionile.modules.auth.events import SessionsRevokedEverywhere
from motionile.modules.auth.repository import AuthRepository

SIGN_OUT_EVERYONE_ACTION: Final = "auth.sessions.signed_out_everyone"
SIGN_OUT_EVERYONE_STARTED_ACTION: Final = "auth.sessions.sign_out_everyone_started"
SIGN_OUT_EVERYONE_REASON: Final = "admin"
BATCH_SIZE: Final = 500
MAX_REASON_LENGTH: Final = 200
OPERATOR_PATTERN: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]{0,99}$")

logger = structlog.get_logger(__name__)


class FamilyStore(Protocol):
    async def live_family_totals(self, started_before: datetime) -> tuple[int, int]: ...

    async def live_family_page(self, started_before: datetime, limit: int) -> list[tuple[UUID, UUID]]: ...

    async def revoke_families(self, family_ids: Sequence[UUID], reason: str, now: datetime) -> int: ...


@dataclass(frozen=True, slots=True)
class LiveSessions:
    users: int
    families: int


@dataclass(frozen=True, slots=True)
class SignOutReport:
    users: int
    families: int
    integrations_revoked: bool


class ReasonTooLongError(ValueError):
    def __init__(self) -> None:
        super().__init__(f"the reason must be at most {MAX_REASON_LENGTH} characters")


class InvalidOperatorError(ValueError):
    def __init__(self) -> None:
        super().__init__("the operator must be 1 to 100 letters, digits or . _ @ + - characters")


class EveryoneSignOut:
    def __init__(
        self,
        resources: Resources,
        store_factory: Callable[[AsyncSession], FamilyStore] = AuthRepository,
        batch_size: int = BATCH_SIZE,
    ) -> None:
        self._resources = resources
        self._store_factory = store_factory
        self._batch_size = batch_size
        self._tokens = AccessTokens(resources.settings.auth, resources.clock, resources.redis_store)
        self._recent = RecentAuthentications(resources.redis_store, resources.clock)

    async def live_sessions(self) -> LiveSessions:
        async with self._resources.database.transaction() as session:
            users, families = await self._store_factory(session).live_family_totals(self._resources.clock.now())
        return LiveSessions(users=users, families=families)

    async def sign_out(self, *, revoke_integrations: bool, reason: str, operator: str) -> SignOutReport:
        if len(reason) > MAX_REASON_LENGTH:
            raise ReasonTooLongError
        if not OPERATOR_PATTERN.fullmatch(operator):
            raise InvalidOperatorError
        started = self._resources.clock.now()
        await self._audit(
            SIGN_OUT_EVERYONE_STARTED_ACTION,
            {"integrationsRevoked": revoke_integrations, "reason": reason, "operator": operator},
        )
        users: set[UUID] = set()
        families = 0
        while True:
            batch = await self._revoke_batch(started, revoke_integrations=revoke_integrations, notified=users)
            if not batch:
                break
            families += len(batch)
            logger.info("auth.sign_out_everyone_batch", families=len(batch), total=families)
        report = SignOutReport(users=len(users), families=families, integrations_revoked=revoke_integrations)
        await self._audit(
            SIGN_OUT_EVERYONE_ACTION,
            {
                "users": report.users,
                "families": report.families,
                "integrationsRevoked": report.integrations_revoked,
                "reason": reason,
                "operator": operator,
            },
        )
        logger.warning(
            "auth.signed_out_everyone",
            users=report.users,
            families=report.families,
            integrations_revoked=report.integrations_revoked,
        )
        return report

    async def _revoke_batch(
        self, started: datetime, *, revoke_integrations: bool, notified: set[UUID]
    ) -> list[tuple[UUID, UUID]]:
        async with self._resources.database.transaction() as session:
            store = self._store_factory(session)
            page = await store.live_family_page(started, self._batch_size)
            if not page:
                return []
            for _, family_id in page:
                await self._tokens.revoke(family_id)
                await self._recent.forget(family_id)
            await store.revoke_families([family_id for _, family_id in page], SIGN_OUT_EVERYONE_REASON, started)
            for user_id in sorted({user_id for user_id, _ in page} - notified):
                notified.add(user_id)
                if revoke_integrations:
                    self._resources.events.publish_after_commit(
                        session, SessionsRevokedEverywhere(user_id=user_id, reason="signed_out_everyone")
                    )
        return page

    async def _audit(self, action: str, metadata: dict[str, object]) -> None:
        async with self._resources.database.transaction() as session:
            event = AuditEvent(action=action, actor_type=ActorType.SYSTEM, metadata=metadata)
            await record(session, event, AuditContext())
