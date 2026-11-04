import asyncio
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import FrozenClock
from motionile.core.db import run_after_commit, run_after_rollback
from motionile.core.events import DomainEvent
from motionile.core.http.safe_client import SafeResponse
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.core.redis import RedisKeyBuilder
from motionile.core.security.encryption import KeyRing
from motionile.modules.audit import AuditContext, AuditEvent
from motionile.modules.publishing.domain import GLOBAL_PUBLISHING_FLAG, Platform
from motionile.modules.publishing.models import AccountCredential, ConnectedAccount, PlatformSpec
from motionile.modules.publishing.oauth import OAuthStateService
from motionile.modules.publishing.providers import (
    ClientCredentials,
    ProviderConfig,
    ProviderRegistry,
)
from motionile.modules.publishing.providers.fake import FakeScript, register_fake_provider
from motionile.modules.publishing.repository import RefreshCandidate
from motionile.modules.publishing.selection import SelectionStore
from motionile.modules.publishing.service import AccountsService
from motionile.modules.publishing.vault import CredentialVault, SealedCredentials

EPOCH = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
USER = UUID("01939a5e-0000-7000-8000-0000000000d1")
OTHER = UUID("01939a5e-0000-7000-8000-0000000000d2")
REDIRECT_BASE = "https://api.motionile.test"
HELD_LOCKS = "held_row_locks"
KEY_ONE = b"1" * 32
KEY_TWO = b"2" * 32


class InMemoryStateStore:
    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.ttls: dict[str, timedelta] = {}

    async def put(self, key: str, value: bytes, ttl: timedelta) -> None:
        self.values[key] = value
        self.ttls[key] = ttl

    async def take(self, key: str) -> bytes | None:
        return self.values.pop(key, None)

    async def peek(self, key: str) -> bytes | None:
        return self.values.get(key)


class StaticFlagGate:
    def __init__(self, enabled: set[str] | None = None) -> None:
        self.enabled = enabled if enabled is not None else set[str]()

    async def is_enabled(self, session: AsyncSession, user_id: UUID, key: str) -> bool:
        del session, user_id
        return key in self.enabled


class StaticRuntime:
    def __init__(self, lead: timedelta = timedelta(hours=1)) -> None:
        self.lead = lead

    async def refresh_lead(self, session: AsyncSession) -> timedelta:
        del session
        return self.lead


def make_spec(platform: Platform, *, enabled: bool = True, **overrides: Any) -> PlatformSpec:
    values: dict[str, Any] = {
        "platform": platform.value,
        "display_name": platform.value.title(),
        "kind": platform.kind.value,
        "content_kind": platform.content_kind.value,
        "is_enabled": enabled,
        "aspects": ["9:16"],
        "min_duration_ms": 0,
        "max_duration_ms": 120_000,
        "max_size_bytes": 1_000_000_000,
        "caption_max_chars": 2_000,
        "title_max_chars": None,
        "hashtag_max": None,
        "counting_method": "characters",
        "rate_limit_per_hour": 60,
        "rate_limit_per_day": None,
        "account_limit_per_day": None,
        "required_settings": [],
        "api_version": None,
        "seed_revision": 1,
        "version": 1,
        "metadata_": {"source_urls": ["https://example.com/docs"], "verified_on": "2026-11-02"},
        "created_at": EPOCH,
        "updated_at": EPOCH,
    }
    values.update(overrides)
    return PlatformSpec(**values)


@dataclass
class PublishingWorld:
    specs: dict[str, PlatformSpec] = field(default_factory=dict[str, PlatformSpec])
    accounts: dict[UUID, ConnectedAccount] = field(default_factory=dict[UUID, ConnectedAccount])
    credentials: dict[UUID, AccountCredential] = field(default_factory=dict[UUID, AccountCredential])
    flags: set[str] = field(default_factory=set[str])
    audits: list[AuditEvent] = field(default_factory=list[AuditEvent])
    events: list[DomainEvent] = field(default_factory=list[DomainEvent])
    transactions: int = 0
    row_locks: dict[UUID, asyncio.Lock] = field(default_factory=dict[UUID, asyncio.Lock])

    async def record_audit(self, session: AsyncSession, event: AuditEvent, context: AuditContext | None = None) -> UUID:
        del session, context
        self.audits.append(event)
        return new_id()

    def store(self, session: AsyncSession) -> "InMemoryPublishingStore":
        return InMemoryPublishingStore(self, session)

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession]:
        self.transactions += 1
        session = AsyncSession()
        try:
            yield session
        except BaseException:
            await run_after_rollback(session)
            raise
        else:
            await run_after_commit(session)
        finally:
            for lock in session.info.pop(HELD_LOCKS, []):
                lock.release()


class InMemoryPublishingStore:
    def __init__(self, world: PublishingWorld, session: AsyncSession | None = None) -> None:
        self._world = world
        self._session = session

    async def list_specs(self) -> list[PlatformSpec]:
        return sorted(self._world.specs.values(), key=lambda spec: spec.platform)

    async def get_spec(self, platform: str, *, lock: bool = False) -> PlatformSpec | None:
        del lock
        return self._world.specs.get(platform)

    async def insert_spec(self, values: dict[str, Any]) -> PlatformSpec:
        spec = PlatformSpec(**values, created_at=EPOCH, updated_at=EPOCH)
        self._world.specs[spec.platform] = spec
        return spec

    async def save_spec(self, spec: PlatformSpec) -> None:
        spec.updated_at = spec.updated_at + timedelta(seconds=1)

    async def ensure_flag(self, key: str, description: str) -> bool:
        del description
        if key in self._world.flags:
            return False
        self._world.flags.add(key)
        return True

    async def page_accounts(
        self, user_id: UUID, cursor: Cursor | None, limit: int, *, include_disconnected: bool
    ) -> list[ConnectedAccount]:
        rows = [
            account
            for account in self._world.accounts.values()
            if account.user_id == user_id and (include_disconnected or account.status != "disconnected")
        ]
        rows.sort(key=lambda account: (account.created_at, account.id), reverse=True)
        if cursor is not None:
            rows = [row for row in rows if (row.created_at, row.id) < (cursor.created_at, cursor.id)]
        return rows[: limit + 1]

    async def get_account(self, user_id: UUID, account_id: UUID, *, lock: bool = False) -> ConnectedAccount | None:
        account = self._world.accounts.get(account_id)
        if account is None or account.user_id != user_id:
            return None
        if lock and self._session is not None:
            held: list[asyncio.Lock] = self._session.info.setdefault(HELD_LOCKS, [])
            row_lock = self._world.row_locks.setdefault(account_id, asyncio.Lock())
            if row_lock not in held:
                await row_lock.acquire()
                held.append(row_lock)
        return account

    async def find_account(self, user_id: UUID, platform: str, external_account_id: str) -> ConnectedAccount | None:
        for account in self._world.accounts.values():
            if (account.user_id, account.platform, account.external_account_id) == (
                user_id,
                platform,
                external_account_id,
            ):
                return account
        return None

    async def count_live_accounts(self, user_id: UUID) -> int:
        return sum(
            1
            for account in self._world.accounts.values()
            if account.user_id == user_id and account.status != "disconnected"
        )

    async def add_account(self, account: ConnectedAccount) -> ConnectedAccount:
        account.id = new_id()
        account.created_at = EPOCH + timedelta(seconds=len(self._world.accounts))
        account.updated_at = account.created_at
        self._world.accounts[account.id] = account
        return account

    async def save_account(self, account: ConnectedAccount) -> None:
        account.updated_at = account.updated_at + timedelta(seconds=1)

    async def due_for_refresh(self, expiring_before: datetime, limit: int) -> list[RefreshCandidate]:
        due = [
            account
            for account in self._world.accounts.values()
            if account.status == "active"
            and account.token_expires_at is not None
            and account.token_expires_at <= expiring_before
        ]
        due.sort(key=lambda account: account.token_expires_at or EPOCH)
        return [RefreshCandidate(account.id, account.user_id, account.platform) for account in due[:limit]]

    async def get_credentials(self, account_id: UUID) -> AccountCredential | None:
        return self._world.credentials.get(account_id)

    async def put_credentials(self, account_id: UUID, sealed: SealedCredentials) -> None:
        self._world.credentials[account_id] = AccountCredential(
            connected_account_id=account_id,
            ciphertext=sealed.ciphertext,
            nonce=sealed.nonce,
            key_version=sealed.key_version,
        )

    async def delete_credentials(self, account_id: UUID) -> bool:
        return self._world.credentials.pop(account_id, None) is not None


def provider_config_for(platform: Platform, _variant: str) -> ProviderConfig:
    return ProviderConfig(
        platform=platform,
        client=ClientCredentials("client-id", SecretStr("client-secret")),
        redirect_uri=f"{REDIRECT_BASE}/v1/publishing/oauth/{platform.value}/callback",
    )


@dataclass
class PublishingHarness:
    world: PublishingWorld
    clock: FrozenClock
    keys: RedisKeyBuilder
    states_store: InMemoryStateStore
    gate: StaticFlagGate
    registry: ProviderRegistry
    script: FakeScript
    vault: CredentialVault
    service: AccountsService
    configured: set[Platform]


def make_harness(
    *,
    world: PublishingWorld | None = None,
    platforms: tuple[Platform, ...] = (Platform.YOUTUBE, Platform.DEVTO),
    key_ring: KeyRing | None = None,
    runtime: StaticRuntime | None = None,
) -> PublishingHarness:
    world = world or PublishingWorld()
    clock = FrozenClock(EPOCH)
    keys = RedisKeyBuilder("test")
    state_store = InMemoryStateStore()
    ring = key_ring or KeyRing({1: KEY_ONE})
    vault = CredentialVault(ring)
    registry = ProviderRegistry()
    script = FakeScript(now=EPOCH)
    gate = StaticFlagGate({GLOBAL_PUBLISHING_FLAG})
    configured = set(platforms)
    for platform in platforms:
        world.specs[platform.value] = make_spec(platform)
        register_fake_provider(registry, platform, script)
        gate.enabled.add(platform.flag_key)
    service = AccountsService(
        transaction=world.transaction,
        store_factory=world.store,
        vault=vault,
        registry=registry,
        http_for=lambda _: NoHttp(),
        config_for=lambda platform, variant: provider_config_for(platform, variant) if platform in configured else None,
        states=OAuthStateService(state_store, keys, clock),
        selections=SelectionStore(state_store, keys, vault),
        gate=gate,
        runtime=runtime or StaticRuntime(),
        publish_event=lambda session, event: _collect(world, session, event),
        clock=clock,
        redirect_base=REDIRECT_BASE,
        audit=world.record_audit,
    )
    return PublishingHarness(world, clock, keys, state_store, gate, registry, script, vault, service, configured)


def _collect(world: PublishingWorld, session: AsyncSession, event: DomainEvent) -> None:
    del session
    world.events.append(event)


class NoHttp:
    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | None = None,
        max_bytes: int | None = None,
    ) -> SafeResponse:
        del headers, content, max_bytes
        raise AssertionError(f"unexpected HTTP call {method} {url}")

    async def post_form(
        self, url: str, data: Mapping[str, str], *, headers: Mapping[str, str] | None = None
    ) -> SafeResponse:
        del data, headers
        raise AssertionError(f"unexpected HTTP call POST {url}")

    def pinned(self, host: str) -> "NoHttp":
        del host
        return self
