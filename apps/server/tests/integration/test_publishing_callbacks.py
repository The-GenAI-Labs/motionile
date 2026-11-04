from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.platform_callbacks import ASID, META_SECRET, THREADS_SECRET, payload_for, sign_request

from motionile.core.clock import FrozenClock
from motionile.core.events import DomainEvent
from motionile.core.ids import new_id
from motionile.core.security.encryption import KeyRing
from motionile.modules.publishing import ConnectedAccount, CredentialVault
from motionile.modules.publishing.callbacks import CallbackSource, PlatformCallbackService
from motionile.modules.publishing.callbacks_repository import SqlCallbackRepository
from motionile.modules.publishing.exceptions import DeletionRequestNotFoundError
from motionile.modules.publishing.models import AccountCredential
from motionile.modules.publishing.providers import TokenSet
from motionile.modules.publishing.repository import SqlPublishingRepository

NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
PLATFORMS = ("facebook", "instagram", "threads")
WEB_ORIGIN = "https://app.motionile.test"


async def make_user(session: AsyncSession) -> UUID:
    user_id = new_id()
    await session.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": user_id})
    return user_id


async def seed_specs(session: AsyncSession) -> None:
    repository = SqlPublishingRepository(session)
    for platform in PLATFORMS:
        await repository.insert_spec(
            {
                "platform": platform,
                "display_name": platform.title(),
                "kind": "oauth",
                "content_kind": "video",
                "aspects": ["9:16"],
                "max_duration_ms": 120_000,
                "max_size_bytes": 1_000_000_000,
                "caption_max_chars": 2_000,
                "rate_limit_per_hour": 60,
                "metadata_": {"sourceUrls": ["https://example.com/docs"], "verifiedOn": "2026-11-02"},
            }
        )


async def add_account(
    session: AsyncSession, user_id: UUID, platform: str, provider_user_id: str | None = ASID
) -> ConnectedAccount:
    account = ConnectedAccount(
        user_id=user_id,
        platform=platform,
        external_account_id=f"{platform}-ext",
        provider_user_id=provider_user_id,
        account_type="page",
        handle="@motion",
        display_name="Motion",
        avatar_url="https://cdn.example/a.jpg",
        scopes=["a"],
        metadata_={"variant": "default"},
    )
    repository = SqlPublishingRepository(session)
    await repository.add_account(account)
    vault = CredentialVault(KeyRing({1: b"1" * 32}))
    await repository.put_credentials(account.id, vault.seal(account.id, TokenSet(access_token=SecretStr("EAAB-token"))))
    return account


@pytest.fixture
def service(rolled_back_session: AsyncSession) -> tuple[PlatformCallbackService, list[DomainEvent]]:
    events: list[DomainEvent] = []

    @asynccontextmanager
    async def transaction() -> AsyncGenerator[AsyncSession]:
        yield rolled_back_session

    built = PlatformCallbackService(
        transaction=transaction,
        store_factory=SqlCallbackRepository,
        secrets_for=lambda source: [META_SECRET if source is CallbackSource.META else THREADS_SECRET],
        clock=FrozenClock(NOW),
        web_origin=WEB_ORIGIN,
        publish_event=lambda _session, event: events.append(event),
    )
    return built, events


async def test_accounts_are_found_by_platform_and_provider_user(rolled_back_session: AsyncSession) -> None:
    await seed_specs(rolled_back_session)
    owner = await make_user(rolled_back_session)
    other = await make_user(rolled_back_session)
    facebook = await add_account(rolled_back_session, owner, "facebook")
    instagram = await add_account(rolled_back_session, owner, "instagram")
    await add_account(rolled_back_session, other, "threads")
    await add_account(rolled_back_session, other, "facebook", provider_user_id="someone-else")
    await add_account(rolled_back_session, other, "instagram", provider_user_id=None)

    found = await SqlCallbackRepository(rolled_back_session).lock_accounts_of(["facebook", "instagram"], ASID)

    assert {account.id for account in found} == {facebook.id, instagram.id}
    assert await SqlCallbackRepository(rolled_back_session).lock_accounts_of(["facebook"], "missing") == []


async def test_credentials_are_deleted_once(rolled_back_session: AsyncSession) -> None:
    await seed_specs(rolled_back_session)
    owner = await make_user(rolled_back_session)
    account = await add_account(rolled_back_session, owner, "facebook")
    repository = SqlCallbackRepository(rolled_back_session)

    assert await repository.delete_credentials(account.id) is True
    assert await repository.delete_credentials(account.id) is False
    assert await rolled_back_session.get(AccountCredential, account.id) is None


async def test_deauthorizing_revokes_the_accounts_and_deletes_their_credentials(
    rolled_back_session: AsyncSession, service: tuple[PlatformCallbackService, list[DomainEvent]]
) -> None:
    callbacks, events = service
    await seed_specs(rolled_back_session)
    owner = await make_user(rolled_back_session)
    facebook = await add_account(rolled_back_session, owner, "facebook")
    threads = await add_account(rolled_back_session, owner, "threads")

    revoked = await callbacks.deauthorize(CallbackSource.META, sign_request(payload_for(), META_SECRET), None)

    assert revoked == 1
    await rolled_back_session.refresh(facebook)
    await rolled_back_session.refresh(threads)
    assert (facebook.status, facebook.last_error) == ("revoked", "platform_deauthorized")
    assert threads.status == "active"
    assert await rolled_back_session.get(AccountCredential, facebook.id) is None
    assert await rolled_back_session.get(AccountCredential, threads.id) is not None
    assert [event.name for event in events] == ["publishing.account_needs_reconnect"]


async def test_a_data_deletion_scrubs_the_accounts_and_is_readable_by_its_code(
    rolled_back_session: AsyncSession, service: tuple[PlatformCallbackService, list[DomainEvent]]
) -> None:
    callbacks, _ = service
    await seed_specs(rolled_back_session)
    owner = await make_user(rolled_back_session)
    facebook = await add_account(rolled_back_session, owner, "facebook")
    instagram = await add_account(rolled_back_session, owner, "instagram")

    receipt = await callbacks.delete_data(CallbackSource.META, sign_request(payload_for(), META_SECRET), None)
    status = await callbacks.deletion_status(receipt.confirmation_code)

    for account in (facebook, instagram):
        await rolled_back_session.refresh(account)
        assert account.status == "disconnected"
        assert account.disconnected_at == NOW
        assert (account.handle, account.display_name, account.avatar_url, account.provider_user_id) == (None,) * 4
        assert account.metadata_ == {}
        assert await rolled_back_session.get(AccountCredential, account.id) is None
    assert receipt.url == f"{WEB_ORIGIN}/legal/data-deletion?code={receipt.confirmation_code}"
    assert (status.status, status.source, status.accounts_removed) == ("completed", "meta", 2)
    with pytest.raises(DeletionRequestNotFoundError):
        await callbacks.deletion_status("0" * 32)


async def test_the_audit_trail_of_a_deletion_holds_no_user_identifier_or_secret(
    rolled_back_session: AsyncSession, service: tuple[PlatformCallbackService, list[DomainEvent]]
) -> None:
    callbacks, _ = service
    await seed_specs(rolled_back_session)
    owner = await make_user(rolled_back_session)
    await add_account(rolled_back_session, owner, "facebook")

    receipt = await callbacks.delete_data(CallbackSource.META, sign_request(payload_for(), META_SECRET), None)

    rows = (
        await rolled_back_session.execute(
            text("SELECT action, target_id, metadata::text FROM audit_log WHERE action LIKE 'publishing.%'")
        )
    ).all()
    serialized = " ".join(f"{action} {target} {metadata}" for action, target, metadata in rows)
    assert receipt.confirmation_code in serialized
    assert ASID not in serialized
    assert "EAAB" not in serialized
    assert META_SECRET.get_secret_value() not in serialized
    assert (
        await rolled_back_session.scalar(
            select(ConnectedAccount.provider_user_id).where(ConnectedAccount.user_id == owner)
        )
    ) is None
