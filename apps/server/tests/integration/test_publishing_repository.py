from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.core.security.encryption import KeyRing
from motionile.modules.platform import FeatureFlag
from motionile.modules.publishing import (
    ConnectedAccount,
    CredentialVault,
    PlatformSpecSeed,
    SealedCredentials,
    SpecSeeder,
)
from motionile.modules.publishing.providers import TokenSet
from motionile.modules.publishing.repository import SqlPublishingRepository, sealed_of

NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)


def spec_values(platform: str = "youtube", **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "platform": platform,
        "display_name": platform.title(),
        "kind": "oauth",
        "content_kind": "video",
        "aspects": ["9:16"],
        "max_duration_ms": 120_000,
        "max_size_bytes": 1_000_000_000,
        "caption_max_chars": 5_000,
        "rate_limit_per_hour": 60,
        "metadata_": {"sourceUrls": ["https://example.com/docs"], "verifiedOn": "2026-11-02"},
    }
    return {**values, **overrides}


async def make_user(session: AsyncSession) -> UUID:
    user_id = new_id()
    await session.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": user_id})
    return user_id


def new_account(user_id: UUID, external_id: str, platform: str = "youtube", **overrides: Any) -> ConnectedAccount:
    return ConnectedAccount(user_id=user_id, platform=platform, external_account_id=external_id, **overrides)


@pytest.fixture
def repository(rolled_back_session: AsyncSession) -> SqlPublishingRepository:
    return SqlPublishingRepository(rolled_back_session)


async def test_specs_are_stored_listed_and_updated(repository: SqlPublishingRepository) -> None:
    await repository.insert_spec(spec_values("youtube"))
    spec = await repository.insert_spec(spec_values("blogger", kind="oauth", content_kind="article"))

    assert spec.created_at is not None
    assert spec.version == 1
    assert spec.is_enabled is False
    assert [item.platform for item in await repository.list_specs()] == ["blogger", "youtube"]
    spec.is_enabled = True
    spec.version += 1
    await repository.save_spec(spec)
    fetched = await repository.get_spec("blogger", lock=True)
    assert fetched is not None
    assert (fetched.is_enabled, fetched.version) == (True, 2)
    assert await repository.get_spec("missing") is None


async def test_flags_are_created_once_and_disabled(
    repository: SqlPublishingRepository, rolled_back_session: AsyncSession
) -> None:
    assert await repository.ensure_flag("publishing.youtube", "Allow YouTube") is True
    assert await repository.ensure_flag("publishing.youtube", "Allow YouTube") is False

    flag = await rolled_back_session.scalar(select(FeatureFlag).where(FeatureFlag.key == "publishing.youtube"))
    assert flag is not None
    assert (flag.enabled, flag.rollout_percentage, flag.rules) == (False, 0, [])


async def test_accounts_are_scoped_to_their_owner(
    repository: SqlPublishingRepository, rolled_back_session: AsyncSession
) -> None:
    await repository.insert_spec(spec_values())
    owner = await make_user(rolled_back_session)
    stranger = await make_user(rolled_back_session)
    account = await repository.add_account(new_account(owner, "channel-1", handle="@motion"))

    assert account.id is not None
    assert account.status == "active"
    assert account.created_at is not None
    assert (await repository.get_account(owner, account.id)) is account
    assert await repository.get_account(stranger, account.id) is None
    assert await repository.find_account(owner, "youtube", "channel-1") is account
    assert await repository.find_account(stranger, "youtube", "channel-1") is None
    assert await repository.page_accounts(stranger, None, 10, include_disconnected=True) == []


async def test_accounts_are_paged_newest_first_and_disconnected_ones_are_hidden_by_default(
    repository: SqlPublishingRepository, rolled_back_session: AsyncSession
) -> None:
    await repository.insert_spec(spec_values())
    owner = await make_user(rolled_back_session)
    created = [await repository.add_account(new_account(owner, f"channel-{index}")) for index in range(3)]
    created[1].status = "disconnected"
    created[1].disconnected_at = NOW
    await repository.save_account(created[1])

    visible = await repository.page_accounts(owner, None, 10, include_disconnected=False)
    everything = await repository.page_accounts(owner, None, 10, include_disconnected=True)
    first_page = await repository.page_accounts(owner, None, 2, include_disconnected=True)
    cursor = Cursor(first_page[1].created_at, first_page[1].id)
    second_page = await repository.page_accounts(owner, cursor, 2, include_disconnected=True)

    assert {account.external_account_id for account in visible} == {"channel-0", "channel-2"}
    assert len(everything) == 3
    assert len(first_page) == 3
    assert [account.id for account in second_page] == [first_page[2].id]
    assert await repository.count_live_accounts(owner) == 2


async def test_accounts_due_for_refresh_are_the_active_ones_expiring_soon(
    repository: SqlPublishingRepository, rolled_back_session: AsyncSession
) -> None:
    await repository.insert_spec(spec_values())
    owner = await make_user(rolled_back_session)
    soon = await repository.add_account(new_account(owner, "soon", token_expires_at=NOW + timedelta(minutes=10)))
    await repository.add_account(new_account(owner, "later", token_expires_at=NOW + timedelta(days=1)))
    await repository.add_account(new_account(owner, "never"))
    await repository.add_account(
        new_account(owner, "expired", status="expired", token_expires_at=NOW - timedelta(minutes=10))
    )

    due = await repository.due_for_refresh(NOW + timedelta(hours=1), 10)

    assert [(candidate.account_id, candidate.user_id, candidate.platform) for candidate in due] == [
        (soon.id, owner, "youtube")
    ]
    assert await repository.due_for_refresh(NOW + timedelta(hours=1), 0) == []


async def test_credentials_are_stored_replaced_read_and_deleted(
    repository: SqlPublishingRepository, rolled_back_session: AsyncSession
) -> None:
    await repository.insert_spec(spec_values())
    owner = await make_user(rolled_back_session)
    account = await repository.add_account(new_account(owner, "channel-1"))
    first = SealedCredentials(ciphertext=b"a" * 40, nonce=b"n" * 12, key_version=1)
    second = SealedCredentials(ciphertext=b"b" * 40, nonce=b"m" * 12, key_version=2)

    assert await repository.get_credentials(account.id) is None
    await repository.put_credentials(account.id, first)
    await repository.put_credentials(account.id, second)
    row = await repository.get_credentials(account.id)

    assert row is not None
    assert sealed_of(row) == second
    assert await repository.delete_credentials(account.id) is True
    assert await repository.delete_credentials(account.id) is False
    assert await repository.get_credentials(account.id) is None


async def test_the_vault_round_trips_through_the_database(
    repository: SqlPublishingRepository, rolled_back_session: AsyncSession
) -> None:
    await repository.insert_spec(spec_values())
    owner = await make_user(rolled_back_session)
    account = await repository.add_account(new_account(owner, "channel-1"))
    vault = CredentialVault(KeyRing({1: b"k" * 32}))

    await repository.put_credentials(account.id, vault.seal(account.id, TokenSet(SecretStr("access-token-value"))))
    row = await repository.get_credentials(account.id)

    assert row is not None
    assert vault.open(account.id, sealed_of(row)).access_token.get_secret_value() == "access-token-value"
    assert b"access-token-value" not in row.ciphertext


@asynccontextmanager
async def reuse(session: AsyncSession) -> AsyncGenerator[AsyncSession]:
    yield session


async def test_the_seeder_writes_specs_and_flags_idempotently(rolled_back_session: AsyncSession) -> None:
    seed = PlatformSpecSeed.model_validate(
        {
            "revision": 1,
            "platform": "x",
            "display_name": "X",
            "kind": "oauth",
            "content_kind": "video",
            "aspects": ["16:9"],
            "max_duration_ms": 140_000,
            "max_size_bytes": 512_000_000,
            "caption_max_chars": 280,
            "counting_method": "x_weighted",
            "rate_limit_per_hour": 20,
            "metadata": {"sourceUrls": ["https://docs.x.com/limits"], "verifiedOn": "2026-11-02"},
        }
    )
    seeder = SpecSeeder(lambda: reuse(rolled_back_session), SqlPublishingRepository)

    first = await seeder.sync([seed])
    second = await seeder.sync([seed])

    assert (first.created, first.flags_created) == (1, 1)
    assert (second.created, second.unchanged, second.flags_created) == (0, 1, 0)
    spec = await SqlPublishingRepository(rolled_back_session).get_spec("x")
    assert spec is not None
    assert (spec.counting_method, spec.is_enabled, spec.seed_revision) == ("x_weighted", False, 1)
    assert spec.metadata_["verifiedOn"] == "2026-11-02"
