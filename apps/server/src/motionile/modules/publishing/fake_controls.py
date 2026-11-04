from collections.abc import Callable, Iterable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import timedelta
from typing import Final, Protocol
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.db import after_commit
from motionile.core.redis import RedisStore
from motionile.modules.platform import FeatureFlag
from motionile.modules.publishing.domain import GLOBAL_PUBLISHING_FLAG, AccountStatus, ConnectionKind, Platform
from motionile.modules.publishing.exceptions import AccountNotFoundError, PlatformSpecNotFoundError
from motionile.modules.publishing.models import ConnectedAccount
from motionile.modules.publishing.providers import TokenSet
from motionile.modules.publishing.repository import PublishingStore
from motionile.modules.publishing.scopes import DEFAULT_VARIANT, scopes_for
from motionile.modules.publishing.vault import CredentialVault

SEEDED_TOKEN_DAYS: Final = 30
FLAGS_GENERATION_TTL: Final = timedelta(days=3650)
FULL_ROLLOUT: Final = 100

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type StoreFactory = Callable[[AsyncSession], PublishingStore]


@dataclass(frozen=True, slots=True)
class SpecOverrides:
    rate_limit_per_hour: int | None = None
    rate_limit_per_day: int | None = None
    account_limit_per_day: int | None = None


@dataclass(frozen=True, slots=True)
class SeededAccount:
    platform: Platform
    external_account_id: str
    handle: str | None = None
    display_name: str | None = None
    status: AccountStatus = AccountStatus.ACTIVE
    provider_user_id: str | None = None


@dataclass(frozen=True, slots=True)
class CreatedAccount:
    id: UUID
    platform: Platform
    external_account_id: str
    handle: str | None
    status: AccountStatus
    credential_markers: tuple[str, ...]


class FlagEnabler(Protocol):
    async def enable(self, session: AsyncSession, actor_id: UUID, keys: Iterable[str]) -> None: ...


class SqlFlagEnabler:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def enable(self, session: AsyncSession, actor_id: UUID, keys: Iterable[str]) -> None:
        changed = False
        for key in keys:
            flag = await session.get(FeatureFlag, key)
            if flag is None:
                session.add(
                    FeatureFlag(
                        key=key,
                        description="Enabled by the test support routes",
                        enabled=True,
                        rollout_percentage=FULL_ROLLOUT,
                        rules=[],
                        updated_by=actor_id,
                    )
                )
                changed = True
            elif not flag.enabled or flag.rollout_percentage != FULL_ROLLOUT:
                flag.enabled = True
                flag.rollout_percentage = FULL_ROLLOUT
                flag.version += 1
                flag.updated_by = actor_id
                changed = True
        await session.flush()
        if changed:
            after_commit(session, self._bump_generation)

    async def _bump_generation(self) -> None:
        await self._redis.increment(
            self._redis.keys.key("platform.flags.generation", "global"), ttl=FLAGS_GENERATION_TTL
        )


def granted_scopes(platform: Platform) -> list[str]:
    if platform.kind is not ConnectionKind.OAUTH:
        return []
    return list(scopes_for(platform, DEFAULT_VARIANT))


def credential_markers(external_account_id: str) -> tuple[str, ...]:
    return (f"fake-access-seeded-{external_account_id}", f"fake-refresh-seeded-{external_account_id}")


class PublishingTestControls:
    def __init__(
        self,
        *,
        transaction: Transaction,
        store_factory: StoreFactory,
        vault: CredentialVault,
        flags: FlagEnabler,
        clock: Clock,
    ) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._vault = vault
        self._flags = flags
        self._clock = clock

    async def enable_platforms(
        self, actor_id: UUID, platforms: Iterable[Platform], overrides: SpecOverrides | None = None
    ) -> list[Platform]:
        chosen = sorted(set(platforms), key=lambda item: item.value)
        async with self._transaction() as session:
            store = self._store_factory(session)
            for platform in chosen:
                spec = await store.get_spec(platform.value, lock=True)
                if spec is None:
                    raise PlatformSpecNotFoundError
                spec.is_enabled = True
                if overrides is not None:
                    if overrides.rate_limit_per_hour is not None:
                        spec.rate_limit_per_hour = overrides.rate_limit_per_hour
                    if overrides.rate_limit_per_day is not None:
                        spec.rate_limit_per_day = overrides.rate_limit_per_day
                    if overrides.account_limit_per_day is not None:
                        spec.account_limit_per_day = overrides.account_limit_per_day
                spec.version += 1
                await store.save_spec(spec)
            await self._flags.enable(session, actor_id, [GLOBAL_PUBLISHING_FLAG, *(item.flag_key for item in chosen)])
        return chosen

    async def seed_account(self, user_id: UUID, seeded: SeededAccount) -> CreatedAccount:
        now = self._clock.now()
        markers = credential_markers(seeded.external_account_id)
        expires_at = now + timedelta(days=SEEDED_TOKEN_DAYS)
        async with self._transaction() as session:
            store = self._store_factory(session)
            account = await store.find_account(user_id, seeded.platform.value, seeded.external_account_id)
            if account is None:
                account = await store.add_account(
                    ConnectedAccount(
                        user_id=user_id, platform=seeded.platform.value, external_account_id=seeded.external_account_id
                    )
                )
            account.provider_user_id = seeded.provider_user_id
            account.handle = seeded.handle
            account.display_name = seeded.display_name
            account.scopes = granted_scopes(seeded.platform)
            account.status = seeded.status.value
            account.token_expires_at = expires_at
            account.last_validated_at = now
            account.last_error = None
            account.refresh_failures = 0
            account.disconnected_at = None
            account.metadata_ = {"variant": DEFAULT_VARIANT}
            await store.save_account(account)
            tokens = TokenSet(
                access_token=SecretStr(markers[0]),
                refresh_token=SecretStr(markers[1]),
                expires_at=expires_at,
                scopes=tuple(account.scopes),
            )
            await store.put_credentials(account.id, self._vault.seal(account.id, tokens))
            return CreatedAccount(
                account.id,
                seeded.platform,
                seeded.external_account_id,
                account.handle,
                AccountStatus(account.status),
                markers,
            )

    async def credentials_stored(self, user_id: UUID, account_id: UUID) -> bool:
        async with self._transaction() as session:
            store = self._store_factory(session)
            account = await store.get_account(user_id, account_id)
            if account is None:
                raise AccountNotFoundError
            return await store.get_credentials(account.id) is not None
