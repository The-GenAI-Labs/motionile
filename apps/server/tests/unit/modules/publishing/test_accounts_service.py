import json
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from tests.fakes.publishing import (
    EPOCH,
    KEY_ONE,
    KEY_TWO,
    OTHER,
    USER,
    PublishingHarness,
    StaticRuntime,
    make_harness,
)

from motionile.core.security.encryption import KeyRing
from motionile.modules.publishing import (
    AccountLimitReachedError,
    AccountNeedsReconnect,
    AccountNotConnectedError,
    AccountNotFoundError,
    AccountStatus,
    CredentialsUnreadableError,
    Platform,
    PlatformNotConfiguredError,
    PlatformNotEnabledError,
)
from motionile.modules.publishing import service as service_module
from motionile.modules.publishing.exceptions import (
    ConnectionKindMismatchError,
    ConnectionRejectedError,
    CredentialFieldsInvalidError,
    OAuthStateInvalidError,
    PlatformUnavailableError,
    SelectionInvalidError,
    SelectionNotFoundError,
    UnknownVariantError,
)
from motionile.modules.publishing.providers import AccountIdentity, ProviderCallError, Stage
from motionile.modules.publishing.repository import sealed_of

KEY = {"api_key": "valid-key-0123456789"}
CHANNEL = AccountIdentity(
    "channel-1",
    handle="@motion",
    display_name="Motion",
    avatar_url="https://images.example/a.png",
    account_type="channel",
)


@pytest.fixture
def harness() -> PublishingHarness:
    built = make_harness()
    built.script.identities = [CHANNEL]
    return built


def state_of(url: str) -> str:
    return parse_qs(urlsplit(url).query)["state"][0]


async def connect_oauth(harness: PublishingHarness, platform: Platform = Platform.YOUTUBE) -> str:
    url = await harness.service.start_oauth(USER, platform, "default")
    outcome = await harness.service.complete_oauth(USER, platform, state_of(url), "auth-code")
    assert outcome.result == "connected"
    (account,) = harness.world.accounts.values()
    return str(account.id)


async def test_connecting_with_a_key_stores_encrypted_credentials_and_returns_no_secret(
    harness: PublishingHarness,
) -> None:
    view = await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)

    assert view.platform is Platform.DEVTO
    assert view.status is AccountStatus.ACTIVE
    assert view.handle == "@motion"
    dumped = json.dumps(view.model_dump(mode="json", by_alias=True))
    assert "valid-key" not in dumped
    assert "fake-access" not in dumped
    (credential,) = harness.world.credentials.values()
    assert b"fake-access" not in credential.ciphertext
    assert b"valid-key" not in credential.ciphertext
    assert credential.key_version == 1
    assert [event.action for event in harness.world.audits] == ["publishing.account_connected"]
    assert "fake-access" not in json.dumps(harness.world.audits[0].metadata)


async def test_a_rejected_key_is_a_stable_validation_problem_and_stores_nothing(harness: PublishingHarness) -> None:
    with pytest.raises(ConnectionRejectedError) as raised:
        await harness.service.connect_with_key(USER, Platform.DEVTO, {"api_key": "invalid"})

    assert raised.value.code == "credentials_rejected"
    assert harness.world.accounts == {}
    assert harness.world.credentials == {}


@pytest.mark.parametrize(
    ("values", "problem"),
    [({}, "missing"), ({"api_key": "k", "extra": "v"}, "unknown_field"), ({"api_key": "k" * 3000}, "too_long")],
)
async def test_credential_fields_are_checked_against_the_provider_descriptor(
    harness: PublishingHarness, values: dict[str, str], problem: str
) -> None:
    with pytest.raises(CredentialFieldsInvalidError) as raised:
        await harness.service.connect_with_key(USER, Platform.DEVTO, values)

    assert problem in {error.type for error in raised.value.errors}


async def test_reconnecting_updates_the_same_account_and_reactivates_it(harness: PublishingHarness) -> None:
    first = await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)
    await harness.service.disconnect_account(USER, first.id)

    second = await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)

    assert second.id == first.id
    assert second.status is AccountStatus.ACTIVE
    assert len(harness.world.accounts) == 1
    assert len(harness.world.credentials) == 1


async def test_a_platform_is_unavailable_until_its_spec_and_both_flags_are_on(harness: PublishingHarness) -> None:
    harness.world.specs["devto"].is_enabled = False
    with pytest.raises(PlatformNotEnabledError):
        await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)
    harness.world.specs["devto"].is_enabled = True

    harness.gate.enabled.discard("publishing.devto")
    with pytest.raises(PlatformNotEnabledError):
        await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)
    harness.gate.enabled.add("publishing.devto")

    harness.gate.enabled.discard("publishing.enabled")
    with pytest.raises(PlatformNotEnabledError):
        await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)


async def test_a_platform_without_a_registered_provider_or_a_spec_is_not_enabled(harness: PublishingHarness) -> None:
    with pytest.raises(PlatformNotEnabledError):
        await harness.service.connect_with_key(USER, Platform.GHOST, KEY)
    del harness.world.specs["devto"]
    with pytest.raises(PlatformNotEnabledError):
        await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)


async def test_a_platform_without_client_credentials_is_not_configured(harness: PublishingHarness) -> None:
    harness.configured.discard(Platform.YOUTUBE)

    with pytest.raises(PlatformNotConfiguredError):
        await harness.service.start_oauth(USER, Platform.YOUTUBE, "default")


async def test_the_connection_kind_and_variant_are_enforced(harness: PublishingHarness) -> None:
    with pytest.raises(ConnectionKindMismatchError):
        await harness.service.connect_with_key(USER, Platform.YOUTUBE, KEY)
    with pytest.raises(ConnectionKindMismatchError):
        await harness.service.start_oauth(USER, Platform.DEVTO, "default")
    with pytest.raises(UnknownVariantError):
        await harness.service.start_oauth(USER, Platform.YOUTUBE, "pages")


async def test_starting_oauth_returns_an_authorization_address_with_state_pkce_and_scopes(
    harness: PublishingHarness,
) -> None:
    url = await harness.service.start_oauth(USER, Platform.YOUTUBE, "default")

    query = parse_qs(urlsplit(url).query)
    assert query["redirect_uri"] == ["https://api.motionile.test/v1/publishing/oauth/youtube/callback"]
    assert "https://www.googleapis.com/auth/youtube.upload" in query["scope"][0]
    assert query["code_challenge"][0]
    assert len(harness.states_store.values) == 1


async def test_completing_oauth_stores_the_account_and_spends_the_state(harness: PublishingHarness) -> None:
    url = await harness.service.start_oauth(USER, Platform.YOUTUBE, "default")
    state = state_of(url)

    outcome = await harness.service.complete_oauth(USER, Platform.YOUTUBE, state, "auth-code")

    assert (outcome.result, outcome.platform) == ("connected", Platform.YOUTUBE)
    (account,) = harness.world.accounts.values()
    assert account.user_id == USER
    assert account.external_account_id == "channel-1"
    assert account.status == "active"
    assert account.token_expires_at == EPOCH + timedelta(hours=1)
    assert "https://www.googleapis.com/auth/youtube.readonly" in account.scopes
    with pytest.raises(OAuthStateInvalidError):
        await harness.service.complete_oauth(USER, Platform.YOUTUBE, state, "auth-code")


async def test_another_user_cannot_complete_a_flow_started_by_someone_else(harness: PublishingHarness) -> None:
    url = await harness.service.start_oauth(USER, Platform.YOUTUBE, "default")

    with pytest.raises(OAuthStateInvalidError):
        await harness.service.complete_oauth(OTHER, Platform.YOUTUBE, state_of(url), "auth-code")

    assert harness.world.accounts == {}
    with pytest.raises(OAuthStateInvalidError):
        await harness.service.complete_oauth(USER, Platform.YOUTUBE, state_of(url), "auth-code")


async def test_a_denied_authorization_is_reported_with_the_providers_stable_code(harness: PublishingHarness) -> None:
    url = await harness.service.start_oauth(USER, Platform.YOUTUBE, "default")

    with pytest.raises(ConnectionRejectedError) as raised:
        await harness.service.complete_oauth(USER, Platform.YOUTUBE, state_of(url), "denied")

    assert raised.value.code == "authorization_denied"


async def test_an_unreachable_platform_during_connection_is_a_bad_gateway(harness: PublishingHarness) -> None:
    harness.script.fail_next(Stage.CONNECT, ProviderCallError("down", status_code=503))
    url = await harness.service.start_oauth(USER, Platform.YOUTUBE, "default")

    with pytest.raises(PlatformUnavailableError):
        await harness.service.complete_oauth(USER, Platform.YOUTUBE, state_of(url), "auth-code")


async def test_several_returned_accounts_go_through_a_selection(harness: PublishingHarness) -> None:
    harness.script.selects_account = True
    harness.script.identities = [AccountIdentity(f"page-{index}", handle=f"page{index}") for index in range(3)]
    url = await harness.service.start_oauth(USER, Platform.YOUTUBE, "default")

    outcome = await harness.service.complete_oauth(USER, Platform.YOUTUBE, state_of(url), "auth-code")

    assert outcome.result == "selection"
    assert outcome.selection_id is not None
    assert harness.world.accounts == {}
    listed = await harness.service.read_selection(USER, outcome.selection_id)
    assert [candidate.external_account_id for candidate in listed.candidates] == ["page-0", "page-1", "page-2"]
    assert "fake-access" not in json.dumps(listed.model_dump(mode="json", by_alias=True))
    stored = [value for value in harness.states_store.values.values() if b"fake-access" in value]
    assert stored == []

    accounts = await harness.service.finish_selection(USER, outcome.selection_id, ["page-2", "page-0"])

    assert [account.external_account_id for account in accounts] == ["page-2", "page-0"]
    assert len(harness.world.credentials) == 2
    with pytest.raises(SelectionNotFoundError):
        await harness.service.finish_selection(USER, outcome.selection_id, ["page-1"])


async def test_a_selection_rejects_unknown_choices_and_other_users(harness: PublishingHarness) -> None:
    harness.script.selects_account = True
    harness.script.identities = [AccountIdentity("page-0"), AccountIdentity("page-1")]
    url = await harness.service.start_oauth(USER, Platform.YOUTUBE, "default")
    outcome = await harness.service.complete_oauth(USER, Platform.YOUTUBE, state_of(url), "auth-code")
    assert outcome.selection_id is not None

    with pytest.raises(SelectionNotFoundError):
        await harness.service.read_selection(OTHER, outcome.selection_id)
    with pytest.raises(SelectionNotFoundError):
        await harness.service.read_selection(USER, "x" * 300)
    with pytest.raises(SelectionInvalidError):
        await harness.service.finish_selection(USER, outcome.selection_id, ["page-9"])


async def test_listing_shows_only_the_owners_accounts_and_pages_with_a_cursor(harness: PublishingHarness) -> None:
    for index in range(3):
        harness.script.identities = [AccountIdentity(f"blog-{index}", handle=f"blog{index}")]
        await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)
    harness.script.identities = [AccountIdentity("someone-else")]
    await harness.service.connect_with_key(OTHER, Platform.DEVTO, KEY)

    first = await harness.service.list_accounts(USER, None, 2, include_disconnected=False)
    assert first.next_cursor is not None
    second = await harness.service.list_accounts(USER, first.next_cursor, 2, include_disconnected=False)

    seen = [item.external_account_id for item in [*first.items, *second.items]]
    assert sorted(seen) == ["blog-0", "blog-1", "blog-2"]
    assert second.next_cursor is None


async def test_the_account_limit_is_enforced(harness: PublishingHarness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_module, "MAX_CONNECTED_ACCOUNTS", 1)
    await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)
    harness.script.identities = [AccountIdentity("second")]

    with pytest.raises(AccountLimitReachedError):
        await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)


async def test_other_users_cannot_validate_or_disconnect_an_account(harness: PublishingHarness) -> None:
    account = await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)

    with pytest.raises(AccountNotFoundError):
        await harness.service.validate_account(OTHER, account.id)
    with pytest.raises(AccountNotFoundError):
        await harness.service.disconnect_account(OTHER, account.id)
    with pytest.raises(AccountNotFoundError):
        await harness.service.validate_account(USER, uuid4())
    assert harness.world.accounts[account.id].status == "active"
    assert harness.world.credentials


async def test_validating_refreshes_the_identity_and_the_validation_time(harness: PublishingHarness) -> None:
    account = await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)
    harness.script.identities = [AccountIdentity("channel-1", handle="@renamed", display_name="Renamed")]
    harness.clock.advance(timedelta(minutes=5))

    view = await harness.service.validate_account(USER, account.id)

    assert view.handle == "@renamed"
    assert view.display_name == "Renamed"
    assert view.last_validated_at == EPOCH + timedelta(minutes=5)
    assert view.status is AccountStatus.ACTIVE


async def test_a_failed_validation_marks_the_account_and_announces_a_reconnect(harness: PublishingHarness) -> None:
    account = await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)
    harness.script.fail_next(Stage.VALIDATE, ProviderCallError("expired", status_code=401))

    view = await harness.service.validate_account(USER, account.id)

    assert view.status is AccountStatus.EXPIRED
    assert view.last_error == "platform_auth"
    (event,) = harness.world.events
    assert isinstance(event, AccountNeedsReconnect)
    assert (event.user_id, event.account_id, event.status) == (USER, account.id, "expired")


async def test_a_platform_outage_during_validation_leaves_the_account_untouched(harness: PublishingHarness) -> None:
    account = await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)
    harness.script.fail_next(Stage.VALIDATE, ProviderCallError("down", status_code=503))

    with pytest.raises(PlatformUnavailableError):
        await harness.service.validate_account(USER, account.id)

    assert harness.world.accounts[account.id].status == "active"
    assert harness.world.events == []


async def test_validating_an_expired_token_refreshes_it_first(harness: PublishingHarness) -> None:
    await connect_oauth(harness)
    (account,) = harness.world.accounts.values()
    harness.clock.advance(timedelta(hours=2))
    harness.script.calls.clear()

    await harness.service.validate_account(USER, account.id)

    assert harness.script.calls == [Stage.REFRESH, Stage.VALIDATE]


async def test_disconnecting_revokes_at_the_platform_deletes_credentials_and_keeps_the_history(
    harness: PublishingHarness,
) -> None:
    account = await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)

    await harness.service.disconnect_account(USER, account.id)
    await harness.service.disconnect_account(USER, account.id)

    stored = harness.world.accounts[account.id]
    assert stored.status == "disconnected"
    assert stored.disconnected_at == EPOCH
    assert harness.world.credentials == {}
    assert harness.script.revoked == ["channel-1"]
    assert harness.world.audits[-1].action == "publishing.account_disconnected"
    with pytest.raises(AccountNotConnectedError):
        await harness.service.validate_account(USER, account.id)
    hidden = await harness.service.list_accounts(USER, None, 10, include_disconnected=False)
    shown = await harness.service.list_accounts(USER, None, 10, include_disconnected=True)
    assert (len(hidden.items), len(shown.items)) == (0, 1)


async def test_a_failed_revocation_still_disconnects_and_deletes_the_credentials(harness: PublishingHarness) -> None:
    account = await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)
    harness.script.fail_next(Stage.REVOKE, ProviderCallError("down", status_code=503))

    await harness.service.disconnect_account(USER, account.id)

    assert harness.world.accounts[account.id].status == "disconnected"
    assert harness.world.credentials == {}
    assert harness.world.audits[-1].metadata["revoked_at_platform"] is False


async def test_credentials_are_re_encrypted_lazily_after_a_key_rotation(harness: PublishingHarness) -> None:
    account = await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)
    assert harness.world.credentials[account.id].key_version == 1
    rotated = make_harness(world=harness.world, key_ring=KeyRing({1: KEY_ONE, 2: KEY_TWO}))
    rotated.script.identities = [CHANNEL]

    await rotated.service.validate_account(USER, account.id)

    row = harness.world.credentials[account.id]
    assert row.key_version == 2
    opened = rotated.vault.open(account.id, sealed_of(row))
    assert opened.access_token.get_secret_value().startswith("fake-access-")


async def test_unreadable_credentials_surface_as_a_reconnect_problem(harness: PublishingHarness) -> None:
    account = await harness.service.connect_with_key(USER, Platform.DEVTO, KEY)
    del harness.world.credentials[account.id]

    with pytest.raises(CredentialsUnreadableError):
        await harness.service.validate_account(USER, account.id)


async def test_the_refresh_task_renews_only_accounts_close_to_expiry(harness: PublishingHarness) -> None:
    await connect_oauth(harness)
    (account,) = harness.world.accounts.values()
    before = harness.world.credentials[account.id].ciphertext
    near = make_harness(world=harness.world, runtime=StaticRuntime(timedelta(minutes=10)))
    near.script.identities = [CHANNEL]

    idle = await near.service.refresh_due_accounts()
    assert (idle.refreshed, idle.failed, idle.expired) == (0, 0, 0)
    assert harness.world.credentials[account.id].ciphertext == before

    report = await harness.service.refresh_due_accounts()

    assert (report.refreshed, report.failed, report.expired) == (1, 0, 0)
    assert harness.world.credentials[account.id].ciphertext != before
    assert account.refresh_failures == 0


async def test_a_refresh_rejected_by_the_platform_expires_the_account_and_notifies(harness: PublishingHarness) -> None:
    await connect_oauth(harness)
    (account,) = harness.world.accounts.values()
    harness.script.fail_next(Stage.REFRESH, ProviderCallError("revoked", status_code=401))

    report = await harness.service.refresh_due_accounts()

    assert (report.refreshed, report.failed, report.expired) == (0, 0, 1)
    assert account.status == "expired"
    (event,) = harness.world.events
    assert isinstance(event, AccountNeedsReconnect)
    assert event.status == "expired"


async def test_a_transient_refresh_failure_is_counted_and_retried_later(harness: PublishingHarness) -> None:
    await connect_oauth(harness)
    (account,) = harness.world.accounts.values()
    harness.script.fail_next(Stage.REFRESH, ProviderCallError("slow", status_code=503))

    report = await harness.service.refresh_due_accounts()

    assert (report.refreshed, report.failed, report.expired) == (0, 1, 0)
    assert account.status == "active"
    assert account.refresh_failures == 1
    assert harness.world.events == []
    recovered = await harness.service.refresh_due_accounts()
    assert recovered.refreshed == 1
    assert account.refresh_failures == 0
