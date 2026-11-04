import asyncio
from datetime import timedelta
from uuid import UUID

from pydantic import SecretStr
from tests.fakes.publishing import EPOCH, USER, PublishingHarness, make_harness

from motionile.core.ids import new_id
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.models import AccountCredential, ConnectedAccount
from motionile.modules.publishing.providers import AccountContext, ProviderConfig, ProviderHttp, TokenSet
from motionile.modules.publishing.providers.fake import FakeProvider, FakeScript, fake_descriptor
from motionile.modules.publishing.repository import sealed_of


class RotatingProvider(FakeProvider):
    def __init__(self, config: ProviderConfig, http: ProviderHttp, script: FakeScript, drop_refresh: bool) -> None:
        super().__init__(config, http, script)
        self.drop_refresh = drop_refresh
        self.seen: list[str] = []

    async def refresh(self, context: AccountContext) -> TokenSet:
        presented = context.tokens.refresh_token
        self.seen.append(presented.get_secret_value() if presented is not None else "")
        await asyncio.sleep(0)
        number = len(self.seen)
        return TokenSet(
            access_token=SecretStr(f"access-{number}"),
            refresh_token=None if self.drop_refresh else SecretStr(f"refresh-{number}"),
            expires_at=EPOCH + timedelta(hours=number),
        )


def rotating(harness: PublishingHarness, *, drop_refresh: bool = False) -> list[RotatingProvider]:
    built: list[RotatingProvider] = []

    def factory(config: ProviderConfig, http: ProviderHttp) -> RotatingProvider:
        provider = RotatingProvider(config, http, harness.script, drop_refresh)
        built.append(provider)
        return provider

    harness.registry.replace(fake_descriptor(Platform.YOUTUBE), factory)
    return built


def add_account(harness: PublishingHarness) -> UUID:
    identifier = new_id()
    harness.world.accounts[identifier] = ConnectedAccount(
        id=identifier,
        user_id=USER,
        platform="youtube",
        external_account_id="channel-1",
        scopes=[],
        status="active",
        token_expires_at=EPOCH + timedelta(minutes=1),
        refresh_failures=0,
        metadata_={},
        created_at=EPOCH,
        updated_at=EPOCH,
    )
    sealed = harness.vault.seal(
        identifier,
        TokenSet(SecretStr("access-0"), SecretStr("refresh-0"), EPOCH + timedelta(minutes=1)),
    )
    harness.world.credentials[identifier] = AccountCredential(
        connected_account_id=identifier,
        ciphertext=sealed.ciphertext,
        nonce=sealed.nonce,
        key_version=sealed.key_version,
    )
    return identifier


def stored(harness: PublishingHarness, account_id: UUID) -> TokenSet:
    return harness.vault.open(account_id, sealed_of(harness.world.credentials[account_id]))


async def test_two_concurrent_refreshes_run_one_after_the_other_and_chain_the_rotated_token() -> None:
    harness = make_harness(platforms=(Platform.YOUTUBE,))
    providers = rotating(harness)
    account_id = add_account(harness)

    outcomes = await asyncio.gather(
        harness.service.refresh_account(USER, account_id), harness.service.refresh_account(USER, account_id)
    )

    assert outcomes == ["refreshed", "refreshed"]
    presented = [value for provider in providers for value in provider.seen]
    assert presented == ["refresh-0", "refresh-1"]
    tokens = stored(harness, account_id)
    assert tokens.access_token.get_secret_value() == "access-1"
    assert tokens.refresh_token is not None
    assert tokens.refresh_token.get_secret_value() == "refresh-1"


async def test_a_second_refresh_that_saw_the_same_expiry_does_not_spend_the_token_again() -> None:
    harness = make_harness(platforms=(Platform.YOUTUBE,))
    providers = rotating(harness)
    account_id = add_account(harness)
    seen = EPOCH + timedelta(minutes=1)

    await asyncio.gather(
        harness.service.refresh_account(USER, account_id, observed_expiry=seen),
        harness.service.refresh_account(USER, account_id, observed_expiry=seen),
        harness.service.refresh_account(USER, account_id, observed_expiry=seen),
    )

    assert [value for provider in providers for value in provider.seen] == ["refresh-0"]
    assert harness.world.accounts[account_id].token_expires_at == EPOCH + timedelta(hours=1)


async def test_concurrent_runtime_contexts_refresh_a_nearly_expired_token_once() -> None:
    harness = make_harness(platforms=(Platform.YOUTUBE,))
    providers = rotating(harness)
    account_id = add_account(harness)

    loaded = await asyncio.gather(
        *(harness.service.runtime_context(USER, account_id) for _ in range(4)),
    )

    assert [value for provider in providers for value in provider.seen] == ["refresh-0"]
    assert {item.context.tokens.access_token.get_secret_value() for item in loaded} == {"access-1"}


async def test_a_refresh_that_returns_no_new_refresh_token_keeps_the_stored_one() -> None:
    harness = make_harness(platforms=(Platform.YOUTUBE,))
    rotating(harness, drop_refresh=True)
    account_id = add_account(harness)

    await harness.service.refresh_account(USER, account_id)

    tokens = stored(harness, account_id)
    assert tokens.access_token.get_secret_value() == "access-1"
    assert tokens.refresh_token is not None
    assert tokens.refresh_token.get_secret_value() == "refresh-0"
