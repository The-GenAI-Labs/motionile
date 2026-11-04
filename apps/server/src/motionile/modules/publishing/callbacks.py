import re
import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final
from urllib.parse import urlencode
from uuid import UUID

import structlog
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.events import DomainEvent
from motionile.modules.audit import ActorType, AuditContext, AuditEvent, record
from motionile.modules.publishing.callbacks_repository import (
    DELETION_ACTION,
    DELETION_TARGET_TYPE,
    CallbackStore,
    CallbackStoreFactory,
)
from motionile.modules.publishing.domain import AccountStatus, Platform
from motionile.modules.publishing.events import AccountNeedsReconnect
from motionile.modules.publishing.exceptions import (
    DeletionRequestNotFoundError,
    PlatformNotConfiguredError,
    SignedRequestInvalidError,
)
from motionile.modules.publishing.models import ConnectedAccount
from motionile.modules.publishing.repository import Transaction
from motionile.modules.publishing.signed_request import SignedRequestError, VerifiedRequest, verify_signed_request

logger = structlog.get_logger(__name__)

CONFIRMATION_CODE_PATTERN: Final = re.compile(r"^[A-Za-z0-9_-]{6,128}$")
DEAUTHORIZED_CODE: Final = "platform_deauthorized"
DELETION_PATH: Final = "/legal/data-deletion"
COMPLETED: Final = "completed"
RECONNECT_GRACE: Final = timedelta(minutes=1)


def reconnected_since(account: ConnectedAccount, issued_at: datetime) -> bool:
    return account.last_validated_at is not None and account.last_validated_at > issued_at + RECONNECT_GRACE


type EventSink = Callable[[AsyncSession, DomainEvent], None]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[UUID]]
type SecretsFor = Callable[[CallbackSource], list[SecretStr]]


class CallbackSource(StrEnum):
    META = "meta"
    THREADS = "threads"

    @property
    def platforms(self) -> tuple[str, ...]:
        if self is CallbackSource.META:
            return (Platform.FACEBOOK.value, Platform.INSTAGRAM.value)
        return (Platform.THREADS.value,)


@dataclass(frozen=True, slots=True)
class DeletionReceipt:
    url: str
    confirmation_code: str


@dataclass(frozen=True, slots=True)
class DeletionStatus:
    confirmation_code: str
    status: str
    source: str
    accounts_removed: int
    completed_at: datetime


def new_confirmation_code() -> str:
    return secrets.token_hex(16)


class PlatformCallbackService:
    def __init__(  # noqa: PLR0913
        self,
        *,
        transaction: Transaction,
        store_factory: CallbackStoreFactory,
        secrets_for: SecretsFor,
        clock: Clock,
        web_origin: str,
        publish_event: EventSink,
        audit: AuditRecorder = record,
        new_code: Callable[[], str] = new_confirmation_code,
    ) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._secrets_for = secrets_for
        self._clock = clock
        self._web_origin = web_origin.rstrip("/")
        self._publish_event = publish_event
        self._audit = audit
        self._new_code = new_code

    def verify(self, source: CallbackSource, signed_request: str) -> VerifiedRequest:
        secrets_list = self._secrets_for(source)
        if not secrets_list:
            raise PlatformNotConfiguredError
        try:
            return verify_signed_request(signed_request, secrets_list, now=self._clock.now())
        except SignedRequestError as error:
            logger.warning("publishing.callback_rejected", source=source.value, reason=error.reason)
            raise SignedRequestInvalidError from None

    async def deauthorize(self, source: CallbackSource, signed_request: str, context: AuditContext | None) -> int:
        verified = self.verify(source, signed_request)
        revoked = 0
        async with self._transaction() as session:
            store = self._store_factory(session)
            for account in await store.lock_accounts_of(source.platforms, verified.user_id):
                if reconnected_since(account, verified.issued_at):
                    continue
                if await self._revoke(session, store, account, source, context):
                    revoked += 1
            await self._audit(
                session,
                AuditEvent(
                    action="publishing.platform_deauthorized",
                    actor_type=ActorType.SYSTEM,
                    target_type="platform_callback",
                    target_id=source.value,
                    metadata={"accountsRevoked": revoked},
                ),
                context,
            )
        return revoked

    async def delete_data(
        self, source: CallbackSource, signed_request: str, context: AuditContext | None
    ) -> DeletionReceipt:
        verified = self.verify(source, signed_request)
        code = self._new_code()
        async with self._transaction() as session:
            store = self._store_factory(session)
            accounts = [
                account
                for account in await store.lock_accounts_of(source.platforms, verified.user_id)
                if not reconnected_since(account, verified.issued_at)
            ]
            for account in accounts:
                await self._erase(session, store, account, source, context)
            await self._audit(
                session,
                AuditEvent(
                    action=DELETION_ACTION,
                    actor_type=ActorType.SYSTEM,
                    target_type=DELETION_TARGET_TYPE,
                    target_id=code,
                    metadata={"source": source.value, "accountsRemoved": len(accounts)},
                ),
                context,
            )
        return DeletionReceipt(url=self.status_url(code), confirmation_code=code)

    async def deletion_status(self, confirmation_code: str) -> DeletionStatus:
        if not CONFIRMATION_CODE_PATTERN.fullmatch(confirmation_code):
            raise DeletionRequestNotFoundError
        async with self._transaction() as session:
            entry = await self._store_factory(session).find_deletion_entry(confirmation_code)
            if entry is None:
                raise DeletionRequestNotFoundError
            metadata: Mapping[str, object] = entry.metadata_
            removed = metadata.get("accountsRemoved")
            return DeletionStatus(
                confirmation_code=confirmation_code,
                status=COMPLETED,
                source=str(metadata.get("source", "")),
                accounts_removed=removed if isinstance(removed, int) and not isinstance(removed, bool) else 0,
                completed_at=entry.created_at,
            )

    def status_url(self, code: str) -> str:
        return f"{self._web_origin}{DELETION_PATH}?{urlencode({'code': code})}"

    async def _revoke(
        self,
        session: AsyncSession,
        store: CallbackStore,
        account: ConnectedAccount,
        source: CallbackSource,
        context: AuditContext | None,
    ) -> bool:
        removed = await store.delete_credentials(account.id)
        if account.status in {AccountStatus.DISCONNECTED.value, AccountStatus.REVOKED.value}:
            return False
        account.status = AccountStatus.REVOKED.value
        account.last_error = DEAUTHORIZED_CODE
        account.token_expires_at = None
        account.last_validated_at = self._clock.now()
        await store.save_account(account)
        self._publish_event(
            session,
            AccountNeedsReconnect(
                user_id=account.user_id,
                account_id=account.id,
                platform=account.platform,
                status=AccountStatus.REVOKED.value,
            ),
        )
        await self._audit(
            session,
            AuditEvent(
                action="publishing.account_deauthorized",
                actor_type=ActorType.SYSTEM,
                actor_user_id=None,
                target_type="connected_account",
                target_id=str(account.id),
                metadata={"platform": account.platform, "source": source.value, "credentialsDeleted": removed},
            ),
            context,
        )
        return True

    async def _erase(
        self,
        session: AsyncSession,
        store: CallbackStore,
        account: ConnectedAccount,
        source: CallbackSource,
        context: AuditContext | None,
    ) -> None:
        await store.delete_credentials(account.id)
        now = self._clock.now()
        account.status = AccountStatus.DISCONNECTED.value
        account.disconnected_at = account.disconnected_at or now
        account.handle = None
        account.display_name = None
        account.avatar_url = None
        account.account_type = None
        account.scopes = []
        account.token_expires_at = None
        account.last_error = None
        account.provider_user_id = None
        account.metadata_ = {}
        await store.save_account(account)
        await self._audit(
            session,
            AuditEvent(
                action="publishing.account_data_deleted",
                actor_type=ActorType.SYSTEM,
                target_type="connected_account",
                target_id=str(account.id),
                metadata={"platform": account.platform, "source": source.value},
            ),
            context,
        )
