import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Final, Literal
from uuid import UUID

import structlog
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.errors import FieldError
from motionile.core.events import DomainEvent
from motionile.core.pagination import Cursor
from motionile.modules.audit import ActorType, AuditContext, AuditEvent, record
from motionile.modules.publishing.domain import (
    GLOBAL_PUBLISHING_FLAG,
    AccountStatus,
    ConnectionKind,
    Platform,
)
from motionile.modules.publishing.events import AccountNeedsReconnect
from motionile.modules.publishing.exceptions import (
    AccountLimitReachedError,
    AccountNeedsReconnectError,
    AccountNotConnectedError,
    AccountNotFoundError,
    AccountRefreshUnavailableError,
    ConnectionKindMismatchError,
    ConnectionRejectedError,
    CredentialFieldsInvalidError,
    CredentialsUnreadableError,
    PlatformNotConfiguredError,
    PlatformNotEnabledError,
    PlatformUnavailableError,
    SelectionInvalidError,
    SelectionNotFoundError,
    UnknownVariantError,
)
from motionile.modules.publishing.models import ConnectedAccount
from motionile.modules.publishing.oauth import OAuthStateService, redirect_uri_for
from motionile.modules.publishing.providers import (
    AccountContext,
    AccountDraft,
    AuthorizationRequest,
    ClassifiedError,
    ConnectRequest,
    ErrorClass,
    OAuthPublisherProvider,
    ProviderConfig,
    ProviderDescriptor,
    ProviderHttp,
    ProviderNotRegisteredError,
    ProviderRegistry,
    ProviderRejectedError,
    PublisherProvider,
    Stage,
    TokenSet,
)
from motionile.modules.publishing.repository import PublishingStore, StoreFactory, Transaction, sealed_of
from motionile.modules.publishing.runtime import FlagGate, PublishingRuntime
from motionile.modules.publishing.schemas import (
    AccountView,
    SelectionCandidateView,
    SelectionView,
)
from motionile.modules.publishing.scopes import DEFAULT_VARIANT, scopes_for
from motionile.modules.publishing.selection import PendingSelection, SelectionStore
from motionile.modules.publishing.vault import CredentialVault

logger = structlog.get_logger(__name__)

MAX_CONNECTED_ACCOUNTS: Final = 50
MAX_LAST_ERROR_CHARS: Final = 500
PUBLISH_REFRESH_MARGIN: Final = timedelta(minutes=2)
REFRESH_BATCH: Final = 200
CODE_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
REJECTED_CODE: Final = "connection_rejected"

type HttpFor = Callable[[ProviderDescriptor], ProviderHttp]
type ConfigFor = Callable[[Platform, str], ProviderConfig | None]
type EventSink = Callable[[AsyncSession, DomainEvent], None]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[UUID]]


@dataclass(frozen=True, slots=True)
class AccountListing:
    items: list[AccountView]
    next_cursor: Cursor | None


@dataclass(frozen=True, slots=True)
class CallbackOutcome:
    result: Literal["connected", "selection", "denied", "failed"]
    platform: Platform
    selection_id: str | None = None
    code: str | None = None


@dataclass(frozen=True, slots=True)
class RefreshReport:
    refreshed: int
    failed: int
    expired: int


@dataclass(frozen=True, slots=True)
class LoadedAccount:
    account_id: UUID
    user_id: UUID
    platform: Platform
    context: AccountContext
    variant: str
    status: AccountStatus = AccountStatus.ACTIVE


def view_of(account: ConnectedAccount) -> AccountView:
    return AccountView.model_validate(account)


def safe_code(code: str) -> str:
    return code if CODE_PATTERN.fullmatch(code) else REJECTED_CODE


class AccountsService:
    def __init__(  # noqa: PLR0913
        self,
        *,
        transaction: Transaction,
        store_factory: StoreFactory,
        vault: CredentialVault,
        registry: ProviderRegistry,
        http_for: HttpFor,
        config_for: ConfigFor,
        states: OAuthStateService,
        selections: SelectionStore,
        gate: FlagGate,
        runtime: PublishingRuntime,
        publish_event: EventSink,
        clock: Clock,
        redirect_base: str,
        audit: AuditRecorder = record,
    ) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._vault = vault
        self._registry = registry
        self._http_for = http_for
        self._config_for = config_for
        self._states = states
        self._selections = selections
        self._gate = gate
        self._runtime = runtime
        self._publish_event = publish_event
        self._clock = clock
        self._redirect_base = redirect_base
        self._audit = audit

    async def list_accounts(
        self, user_id: UUID, cursor: Cursor | None, limit: int, *, include_disconnected: bool
    ) -> AccountListing:
        async with self._transaction() as session:
            rows = await self._store_factory(session).page_accounts(
                user_id, cursor, limit, include_disconnected=include_disconnected
            )
        shown = rows[:limit]
        next_cursor = Cursor(shown[-1].created_at, shown[-1].id) if len(rows) > limit and shown else None
        return AccountListing([view_of(row) for row in shown], next_cursor)

    async def start_oauth(self, user_id: UUID, platform: Platform, variant: str) -> str:
        provider, descriptor = await self._prepare(user_id, platform, variant, ConnectionKind.OAUTH)
        if not isinstance(provider, OAuthPublisherProvider):
            raise ConnectionKindMismatchError
        issued = await self._states.issue(user_id, platform, variant, pkce=descriptor.uses_pkce)
        return provider.authorization_url(
            AuthorizationRequest(
                state=issued.state,
                redirect_uri=redirect_uri_for(self._redirect_base, platform),
                scopes=scopes_for(platform, variant),
                variant=variant,
                code_challenge=issued.code_challenge,
            )
        )

    async def complete_oauth(
        self, user_id: UUID, platform: Platform, state: str, code: str, context: AuditContext | None = None
    ) -> CallbackOutcome:
        pending = await self._states.consume(state, user_id, platform)
        provider, _ = await self._prepare(user_id, platform, pending.variant, ConnectionKind.OAUTH)
        scopes = scopes_for(platform, pending.variant)
        request = ConnectRequest(
            variant=pending.variant,
            scopes=scopes,
            code=code,
            redirect_uri=redirect_uri_for(self._redirect_base, platform),
            code_verifier=SecretStr(pending.verifier) if pending.verifier is not None else None,
        )
        drafts = await self._connect(provider, request, platform)
        if provider.descriptor.selects_account and len(drafts) > 1:
            selection_id = await self._selections.create(
                user_id, PendingSelection(platform, pending.variant, scopes, tuple(drafts))
            )
            return CallbackOutcome("selection", platform, selection_id=selection_id)
        await self._persist(user_id, platform, pending.variant, scopes, drafts, context)
        return CallbackOutcome("connected", platform)

    async def connect_with_key(
        self, user_id: UUID, platform: Platform, values: Mapping[str, str], context: AuditContext | None = None
    ) -> AccountView:
        provider, descriptor = await self._prepare(user_id, platform, DEFAULT_VARIANT, ConnectionKind.API_KEY)
        credentials = checked_fields(descriptor, values)
        drafts = await self._connect(provider, ConnectRequest(credentials=credentials), platform)
        if len(drafts) != 1:
            raise ConnectionRejectedError(code=REJECTED_CODE)
        persisted = await self._persist(user_id, platform, DEFAULT_VARIANT, (), drafts, context)
        return persisted[0]

    async def read_selection(self, user_id: UUID, selection_id: str) -> SelectionView:
        pending = await self._selections.read(user_id, selection_id)
        if pending is None:
            raise SelectionNotFoundError
        return SelectionView(
            selection_id=selection_id,
            platform=pending.platform,
            candidates=[
                SelectionCandidateView(
                    external_account_id=draft.identity.external_id,
                    account_type=draft.identity.account_type,
                    handle=draft.identity.handle,
                    display_name=draft.identity.display_name,
                    avatar_url=draft.identity.avatar_url,
                )
                for draft in pending.drafts
            ],
        )

    async def finish_selection(
        self, user_id: UUID, selection_id: str, chosen: list[str], context: AuditContext | None = None
    ) -> list[AccountView]:
        pending = await self._selections.read(user_id, selection_id)
        if pending is None:
            raise SelectionNotFoundError
        by_id = {draft.identity.external_id: draft for draft in pending.drafts}
        if not set(chosen) <= set(by_id):
            raise SelectionInvalidError
        if await self._selections.take(user_id, selection_id) is None:
            raise SelectionNotFoundError
        await self._prepare(user_id, pending.platform, pending.variant, ConnectionKind.OAUTH)
        drafts = [by_id[external_id] for external_id in chosen]
        return await self._persist(user_id, pending.platform, pending.variant, pending.scopes, drafts, context)

    async def validate_account(self, user_id: UUID, account_id: UUID) -> AccountView:
        loaded = await self._load(user_id, account_id)
        if self._token_expired(loaded.context.tokens):
            await self.refresh_account(user_id, account_id, observed_expiry=loaded.context.tokens.expires_at)
            loaded = await self._load(user_id, account_id)
        provider = self._provider_for(loaded.platform, loaded.variant)
        try:
            result = await provider.validate(loaded.context)
        except Exception as error:
            return await self._after_validation_failure(provider, loaded, error)
        async with self._transaction() as session:
            account = await self._require_live(self._store_factory(session), user_id, account_id)
            identity = result.identity
            account.handle = identity.handle or account.handle
            account.display_name = identity.display_name or account.display_name
            account.avatar_url = identity.avatar_url or account.avatar_url
            account.scopes = list(result.scopes) or account.scopes
            account.status = AccountStatus.ACTIVE.value
            account.last_error = None
            account.last_validated_at = self._clock.now()
            await self._store_factory(session).save_account(account)
            return view_of(account)

    async def require_live_account(self, user_id: UUID, account_id: UUID) -> None:
        async with self._transaction() as session:
            account = await self._store_factory(session).get_account(user_id, account_id)
            if account is None:
                raise AccountNotFoundError
            if account.status == AccountStatus.DISCONNECTED.value:
                raise AccountNotConnectedError

    async def runtime_context(self, user_id: UUID, account_id: UUID) -> LoadedAccount:
        loaded = await self._load(user_id, account_id)
        if loaded.status is not AccountStatus.ACTIVE:
            raise AccountNeedsReconnectError
        if not self._token_expiring(loaded.context.tokens):
            return loaded
        outcome = await self.refresh_account(user_id, account_id, observed_expiry=loaded.context.tokens.expires_at)
        if outcome == "expired":
            raise AccountNeedsReconnectError
        reloaded = await self._load(user_id, account_id)
        if outcome == "failed" and self._token_expired(reloaded.context.tokens):
            raise AccountRefreshUnavailableError
        return reloaded

    def provider_of(self, loaded: LoadedAccount) -> PublisherProvider:
        return self._provider_for(loaded.platform, loaded.variant)

    async def flag_failure(self, user_id: UUID, account_id: UUID, code: str) -> None:
        await self._mark_unusable(user_id, account_id, AccountStatus.EXPIRED, code)

    async def disconnect_account(self, user_id: UUID, account_id: UUID, context: AuditContext | None = None) -> None:
        async with self._transaction() as session:
            account = await self._store_factory(session).get_account(user_id, account_id)
            if account is None:
                raise AccountNotFoundError
            if account.status == AccountStatus.DISCONNECTED.value:
                return
        revoked = await self._revoke_best_effort(user_id, account_id)
        async with self._transaction() as session:
            store = self._store_factory(session)
            account = await self._require_known(store, user_id, account_id)
            await store.delete_credentials(account.id)
            account.status = AccountStatus.DISCONNECTED.value
            account.disconnected_at = self._clock.now()
            account.token_expires_at = None
            account.last_error = None
            await store.save_account(account)
            await self._audit(
                session,
                AuditEvent(
                    action="publishing.account_disconnected",
                    actor_type=ActorType.USER,
                    actor_user_id=user_id,
                    target_type="connected_account",
                    target_id=str(account.id),
                    metadata={"platform": account.platform, "revoked_at_platform": revoked},
                ),
                context,
            )

    async def refresh_due_accounts(self) -> RefreshReport:
        async with self._transaction() as session:
            lead = await self._runtime.refresh_lead(session)
            candidates = await self._store_factory(session).due_for_refresh(self._clock.now() + lead, REFRESH_BATCH)
        refreshed = failed = expired = 0
        for candidate in candidates:
            try:
                outcome = await self.refresh_account(candidate.user_id, candidate.account_id)
            except Exception:
                logger.exception("publishing.refresh_crashed", platform=candidate.platform)
                failed += 1
                continue
            refreshed += outcome == "refreshed"
            failed += outcome == "failed"
            expired += outcome == "expired"
        return RefreshReport(refreshed=refreshed, failed=failed, expired=expired)

    async def refresh_account(
        self, user_id: UUID, account_id: UUID, *, observed_expiry: datetime | None = None
    ) -> Literal["refreshed", "failed", "expired"]:
        async with self._transaction() as session:
            store = self._store_factory(session)
            account = await self._require_live(store, user_id, account_id)
            loaded = await self._open(store, user_id, account)
            current = loaded.context.tokens
            if observed_expiry is not None and current.expires_at != observed_expiry:
                return "refreshed"
            provider = self._provider_for(loaded.platform, loaded.variant)
            try:
                renewed = await provider.refresh(loaded.context)
            except Exception as error:
                classified = provider.classify_error(error, Stage.REFRESH)
                if classified.error_class in {ErrorClass.AUTH, ErrorClass.REJECTED, ErrorClass.VALIDATION}:
                    await self._flag_unusable(session, store, account, AccountStatus.EXPIRED, classified.code)
                    return "expired"
                account.refresh_failures += 1
                account.last_error = classified.code[:MAX_LAST_ERROR_CHARS]
                await store.save_account(account)
                return "failed"
            kept = (
                renewed if renewed.refresh_token is not None else replace(renewed, refresh_token=current.refresh_token)
            )
            await store.put_credentials(account.id, self._vault.seal(account.id, kept))
            account.token_expires_at = kept.expires_at
            account.refresh_failures = 0
            account.last_error = None
            if kept.scopes:
                account.scopes = list(kept.scopes)
            await store.save_account(account)
            return "refreshed"

    async def _prepare(
        self, user_id: UUID, platform: Platform, variant: str, kind: ConnectionKind
    ) -> tuple[PublisherProvider, ProviderDescriptor]:
        try:
            descriptor = self._registry.descriptor(platform)
        except ProviderNotRegisteredError as error:
            raise PlatformNotEnabledError from error
        if descriptor.kind is not kind:
            raise ConnectionKindMismatchError
        if variant not in descriptor.variants:
            raise UnknownVariantError
        async with self._transaction() as session:
            await self._require_available(session, user_id, platform)
        return self._provider_for(platform, variant), descriptor

    async def _require_available(self, session: AsyncSession, user_id: UUID, platform: Platform) -> None:
        spec = await self._store_factory(session).get_spec(platform.value)
        if spec is None or not spec.is_enabled:
            raise PlatformNotEnabledError
        for key in (GLOBAL_PUBLISHING_FLAG, platform.flag_key):
            if not await self._gate.is_enabled(session, user_id, key):
                raise PlatformNotEnabledError

    def _provider_for(self, platform: Platform, variant: str) -> PublisherProvider:
        config = self._config_for(platform, variant)
        if config is None:
            raise PlatformNotConfiguredError
        descriptor = self._registry.descriptor(platform)
        return self._registry.build(config, self._http_for(descriptor))

    async def _connect(
        self, provider: PublisherProvider, request: ConnectRequest, platform: Platform
    ) -> list[AccountDraft]:
        try:
            result = await provider.connect(request)
        except ProviderRejectedError as error:
            raise ConnectionRejectedError(error.message, code=safe_code(error.code)) from None
        except Exception as error:
            classified = provider.classify_error(error, Stage.CONNECT)
            logger.warning("publishing.connect_failed", platform=platform.value, code=classified.code)
            raise self._connect_error(classified) from None
        return list(result.accounts)

    @staticmethod
    def _connect_error(classified: ClassifiedError) -> Exception:
        if classified.error_class in {ErrorClass.RATE_LIMITED, ErrorClass.TRANSIENT}:
            return PlatformUnavailableError(code="platform_unavailable")
        return ConnectionRejectedError(classified.message, code=safe_code(classified.code))

    async def _persist(  # noqa: PLR0913, PLR0917
        self,
        user_id: UUID,
        platform: Platform,
        variant: str,
        scopes: tuple[str, ...],
        drafts: list[AccountDraft],
        context: AuditContext | None,
    ) -> list[AccountView]:
        views: list[AccountView] = []
        async with self._transaction() as session:
            store = self._store_factory(session)
            for draft in drafts:
                account = await self._upsert_account(store, user_id, platform, variant, scopes, draft)
                await store.put_credentials(account.id, self._vault.seal(account.id, draft.tokens))
                await self._audit(
                    session,
                    AuditEvent(
                        action="publishing.account_connected",
                        actor_type=ActorType.USER,
                        actor_user_id=user_id,
                        target_type="connected_account",
                        target_id=str(account.id),
                        metadata={"platform": platform.value, "variant": variant},
                    ),
                    context,
                )
                views.append(view_of(account))
        return views

    async def _upsert_account(  # noqa: PLR0913, PLR0917
        self,
        store: PublishingStore,
        user_id: UUID,
        platform: Platform,
        variant: str,
        scopes: tuple[str, ...],
        draft: AccountDraft,
    ) -> ConnectedAccount:
        repository = store
        identity = draft.identity
        account = await repository.find_account(user_id, platform.value, identity.external_id)
        if account is None:
            if await repository.count_live_accounts(user_id) >= MAX_CONNECTED_ACCOUNTS:
                raise AccountLimitReachedError
            account = ConnectedAccount(
                user_id=user_id, platform=platform.value, external_account_id=identity.external_id
            )
            await repository.add_account(account)
        account.provider_user_id = identity.provider_user_id
        account.account_type = identity.account_type
        account.handle = identity.handle
        account.display_name = identity.display_name
        account.avatar_url = identity.avatar_url
        account.scopes = list(draft.tokens.scopes or scopes)
        account.status = AccountStatus.ACTIVE.value
        account.token_expires_at = draft.tokens.expires_at
        account.last_validated_at = self._clock.now()
        account.last_error = None
        account.refresh_failures = 0
        account.disconnected_at = None
        account.metadata_ = {**identity.metadata, "variant": variant}
        await repository.save_account(account)
        return account

    async def _load(self, user_id: UUID, account_id: UUID) -> LoadedAccount:
        async with self._transaction() as session:
            store = self._store_factory(session)
            account = await self._require_live(store, user_id, account_id)
            return await self._open(store, user_id, account)

    async def _open(self, store: PublishingStore, user_id: UUID, account: ConnectedAccount) -> LoadedAccount:
        row = await store.get_credentials(account.id)
        if row is None:
            raise CredentialsUnreadableError
        sealed = sealed_of(row)
        tokens = self._vault.open(account.id, sealed)
        if self._vault.needs_rotation(sealed):
            await store.put_credentials(account.id, self._vault.seal(account.id, tokens))
        context = AccountContext(
            account_id=account.id,
            external_account_id=account.external_account_id,
            tokens=tokens,
            account_type=account.account_type,
            handle=account.handle,
            scopes=tuple(account.scopes),
            metadata=dict(account.metadata_),
        )
        return LoadedAccount(
            account.id,
            user_id,
            Platform(account.platform),
            context,
            str(account.metadata_.get("variant", DEFAULT_VARIANT)),
            AccountStatus(account.status),
        )

    async def _require_known(self, store: PublishingStore, user_id: UUID, account_id: UUID) -> ConnectedAccount:
        account = await store.get_account(user_id, account_id, lock=True)
        if account is None:
            raise AccountNotFoundError
        return account

    async def _require_live(self, store: PublishingStore, user_id: UUID, account_id: UUID) -> ConnectedAccount:
        account = await self._require_known(store, user_id, account_id)
        if account.status == AccountStatus.DISCONNECTED.value:
            raise AccountNotConnectedError
        return account

    async def _after_validation_failure(
        self, provider: PublisherProvider, loaded: LoadedAccount, error: Exception
    ) -> AccountView:
        classified = provider.classify_error(error, Stage.VALIDATE)
        if classified.error_class is ErrorClass.AUTH:
            await self._mark_unusable(loaded.user_id, loaded.account_id, AccountStatus.EXPIRED, classified.code)
        elif classified.error_class in {ErrorClass.REJECTED, ErrorClass.VALIDATION}:
            await self._mark_unusable(loaded.user_id, loaded.account_id, AccountStatus.REVOKED, classified.code)
        else:
            logger.warning("publishing.validate_unavailable", platform=loaded.platform.value, code=classified.code)
            raise PlatformUnavailableError(code="platform_unavailable")
        async with self._transaction() as session:
            account = await self._require_known(self._store_factory(session), loaded.user_id, loaded.account_id)
            return view_of(account)

    def _token_expiring(self, tokens: TokenSet) -> bool:
        return (
            tokens.refresh_token is not None
            and tokens.expires_at is not None
            and tokens.expires_at <= self._clock.now() + PUBLISH_REFRESH_MARGIN
        )

    def _token_expired(self, tokens: TokenSet) -> bool:
        return (
            tokens.refresh_token is not None
            and tokens.expires_at is not None
            and tokens.expires_at <= self._clock.now()
        )

    async def _mark_unusable(self, user_id: UUID, account_id: UUID, status: AccountStatus, code: str) -> None:
        async with self._transaction() as session:
            store = self._store_factory(session)
            account = await self._require_known(store, user_id, account_id)
            await self._flag_unusable(session, store, account, status, code)

    async def _flag_unusable(
        self, session: AsyncSession, store: PublishingStore, account: ConnectedAccount, status: AccountStatus, code: str
    ) -> None:
        if account.status == AccountStatus.DISCONNECTED.value:
            return
        account.status = status.value
        account.last_error = code[:MAX_LAST_ERROR_CHARS]
        account.last_validated_at = self._clock.now()
        await store.save_account(account)
        self._publish_event(
            session,
            AccountNeedsReconnect(
                user_id=account.user_id, account_id=account.id, platform=account.platform, status=status.value
            ),
        )

    async def _revoke_best_effort(self, user_id: UUID, account_id: UUID) -> bool:
        try:
            loaded = await self._load(user_id, account_id)
            provider = self._provider_for(loaded.platform, loaded.variant)
            if not provider.descriptor.revocable:
                return False
            await provider.revoke(loaded.context)
        except Exception:
            logger.warning("publishing.revoke_failed", account_id=str(account_id))
            return False
        return True


def checked_fields(descriptor: ProviderDescriptor, values: Mapping[str, str]) -> dict[str, SecretStr]:
    known = {item.name: item for item in descriptor.credential_fields}
    errors: list[FieldError] = []
    for name in values:
        if name not in known:
            errors.append(FieldError(field=f"credentials.{name}", message="Unknown field.", type="unknown_field"))
    for name, item in known.items():
        value = values.get(name)
        if value is None:
            if item.required:
                errors.append(FieldError(field=f"credentials.{name}", message="Required.", type="missing"))
        elif len(value) > item.max_length:
            errors.append(FieldError(field=f"credentials.{name}", message="Too long.", type="too_long"))
    if errors:
        raise CredentialFieldsInvalidError(errors=errors)
    return {name: SecretStr(value) for name, value in values.items()}
