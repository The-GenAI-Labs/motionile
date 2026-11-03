import json
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from tests.fakes.platform_callbacks import (
    ASID,
    META_SECRET,
    THREADS_SECRET,
    WEB_ORIGIN,
    CallbackHarness,
    add_account,
    make_callback_harness,
    payload_for,
    sign_request,
)
from tests.fakes.publishing import EPOCH, OTHER

from motionile.modules.publishing.callbacks import CallbackSource
from motionile.modules.publishing.events import AccountNeedsReconnect
from motionile.modules.publishing.exceptions import (
    DeletionRequestNotFoundError,
    PlatformNotConfiguredError,
    SignedRequestInvalidError,
)

META_REQUEST = sign_request(payload_for(), META_SECRET)
THREADS_REQUEST = sign_request(payload_for(), THREADS_SECRET)


@pytest.fixture
def harness() -> CallbackHarness:
    return make_callback_harness()


async def test_deauthorizing_revokes_every_facebook_and_instagram_account_of_the_meta_user(
    harness: CallbackHarness,
) -> None:
    facebook = add_account(harness.world, "facebook")
    instagram = add_account(harness.world, "instagram")
    threads = add_account(harness.world, "threads")
    stranger = add_account(harness.world, "facebook", provider_user_id="999", user_id=OTHER)

    revoked = await harness.service.deauthorize(CallbackSource.META, META_REQUEST, None)

    assert revoked == 2
    for account in (facebook, instagram):
        assert account.status == "revoked"
        assert account.last_error == "platform_deauthorized"
        assert account.token_expires_at is None
        assert account.id not in harness.world.credentials
    assert threads.status == "active"
    assert threads.id in harness.world.credentials
    assert stranger.status == "active"
    assert stranger.id in harness.world.credentials


async def test_deauthorizing_notifies_the_owner_and_audits_without_secrets(harness: CallbackHarness) -> None:
    account = add_account(harness.world, "facebook")

    await harness.service.deauthorize(CallbackSource.META, META_REQUEST, None)

    events = [event for event in harness.world.events if isinstance(event, AccountNeedsReconnect)]
    assert [(event.user_id, event.account_id, event.status) for event in events] == [
        (account.user_id, account.id, "revoked")
    ]
    assert [event.action for event in harness.world.audits] == [
        "publishing.account_deauthorized",
        "publishing.platform_deauthorized",
    ]
    serialized = json.dumps([event.model_dump(mode="json") for event in harness.world.audits])
    assert "EAAB" not in serialized
    assert META_SECRET.get_secret_value() not in serialized
    assert ASID not in serialized
    assert harness.world.audits[-1].metadata == {"accountsRevoked": 1}


async def test_deauthorizing_twice_is_idempotent_and_leaves_disconnected_accounts_alone(
    harness: CallbackHarness,
) -> None:
    add_account(harness.world, "facebook")
    gone = add_account(harness.world, "instagram", status="disconnected")

    first = await harness.service.deauthorize(CallbackSource.META, META_REQUEST, None)
    second = await harness.service.deauthorize(CallbackSource.META, META_REQUEST, None)

    assert (first, second) == (1, 0)
    assert gone.status == "disconnected"
    assert len([e for e in harness.world.events if isinstance(e, AccountNeedsReconnect)]) == 1


async def test_an_unknown_user_is_acknowledged_without_touching_anything(harness: CallbackHarness) -> None:
    account = add_account(harness.world, "facebook", provider_user_id="someone-else")

    revoked = await harness.service.deauthorize(CallbackSource.META, META_REQUEST, None)

    assert revoked == 0
    assert account.status == "active"
    assert account.id in harness.world.credentials


async def test_threads_uninstall_only_touches_threads_accounts(harness: CallbackHarness) -> None:
    threads = add_account(harness.world, "threads")
    facebook = add_account(harness.world, "facebook")

    revoked = await harness.service.deauthorize(CallbackSource.THREADS, THREADS_REQUEST, None)

    assert revoked == 1
    assert threads.status == "revoked"
    assert facebook.status == "active"


async def test_a_data_deletion_disconnects_scrubs_and_returns_a_confirmation_code_and_status_url(
    harness: CallbackHarness,
) -> None:
    facebook = add_account(harness.world, "facebook")
    instagram = add_account(harness.world, "instagram")
    kept = add_account(harness.world, "threads")

    receipt = await harness.service.delete_data(CallbackSource.META, META_REQUEST, None)

    assert receipt.confirmation_code == "code" + "0" * 27 + "1"
    assert receipt.url == f"{WEB_ORIGIN}/legal/data-deletion?code={receipt.confirmation_code}"
    for account in (facebook, instagram):
        assert account.status == "disconnected"
        assert account.disconnected_at == EPOCH
        assert (account.handle, account.display_name, account.avatar_url, account.account_type) == (None,) * 4
        assert account.scopes == []
        assert account.metadata_ == {}
        assert account.provider_user_id is None
        assert account.external_account_id.endswith("-ext")
        assert account.id not in harness.world.credentials
    assert kept.status == "active"
    assert kept.handle == "@threads"


async def test_the_deletion_request_is_audited_and_readable_by_its_code(harness: CallbackHarness) -> None:
    add_account(harness.world, "facebook")
    add_account(harness.world, "instagram")

    receipt = await harness.service.delete_data(CallbackSource.META, META_REQUEST, None)
    status = await harness.service.deletion_status(receipt.confirmation_code)

    audit = harness.world.audits[-1]
    assert (audit.action, audit.target_type, audit.target_id) == (
        "publishing.data_deletion_requested",
        "data_deletion_request",
        receipt.confirmation_code,
    )
    assert audit.metadata == {"source": "meta", "accountsRemoved": 2}
    assert (status.status, status.source, status.accounts_removed) == ("completed", "meta", 2)
    assert status.completed_at == datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
    assert ASID not in json.dumps([event.model_dump(mode="json") for event in harness.world.audits])


async def test_a_deletion_for_a_user_without_accounts_still_gets_a_receipt(harness: CallbackHarness) -> None:
    receipt = await harness.service.delete_data(CallbackSource.META, META_REQUEST, None)

    assert (await harness.service.deletion_status(receipt.confirmation_code)).accounts_removed == 0


async def test_threads_deletion_uses_the_threads_secret_and_platform(harness: CallbackHarness) -> None:
    threads = add_account(harness.world, "threads")
    facebook = add_account(harness.world, "facebook")

    receipt = await harness.service.delete_data(CallbackSource.THREADS, THREADS_REQUEST, None)

    assert threads.status == "disconnected"
    assert facebook.status == "active"
    assert (await harness.service.deletion_status(receipt.confirmation_code)).source == "threads"


@pytest.mark.parametrize("code", ["unknown-code-000000", "short", "has space and more", "x" * 129, "../etc/passwd"])
async def test_unknown_or_malformed_confirmation_codes_are_not_found(harness: CallbackHarness, code: str) -> None:
    with pytest.raises(DeletionRequestNotFoundError):
        await harness.service.deletion_status(code)


async def test_a_bad_signature_changes_nothing_and_is_not_audited(harness: CallbackHarness) -> None:
    account = add_account(harness.world, "facebook")
    forged = sign_request(payload_for(), SecretStr("attacker-secret"))

    with pytest.raises(SignedRequestInvalidError):
        await harness.service.deauthorize(CallbackSource.META, forged, None)
    with pytest.raises(SignedRequestInvalidError):
        await harness.service.delete_data(CallbackSource.META, forged, None)

    assert account.status == "active"
    assert account.id in harness.world.credentials
    assert harness.world.audits == []
    assert harness.world.events == []


async def test_the_other_apps_secret_does_not_verify(harness: CallbackHarness) -> None:
    with pytest.raises(SignedRequestInvalidError):
        await harness.service.deauthorize(CallbackSource.META, THREADS_REQUEST, None)
    with pytest.raises(SignedRequestInvalidError):
        await harness.service.deauthorize(CallbackSource.THREADS, META_REQUEST, None)


async def test_an_old_signed_request_is_a_replay(harness: CallbackHarness) -> None:
    stale = sign_request(payload_for(issued_at=int(EPOCH.timestamp()) - 3 * 24 * 3600), META_SECRET)

    with pytest.raises(SignedRequestInvalidError):
        await harness.service.delete_data(CallbackSource.META, stale, None)


async def test_a_replayed_request_cannot_revoke_an_account_reconnected_after_it_was_issued(
    harness: CallbackHarness,
) -> None:
    reconnected = add_account(harness.world, "facebook")
    reconnected.last_validated_at = EPOCH + timedelta(minutes=5)
    untouched = add_account(harness.world, "instagram")
    untouched.last_validated_at = EPOCH + timedelta(seconds=30)

    revoked = await harness.service.deauthorize(CallbackSource.META, META_REQUEST, None)

    assert revoked == 1
    assert reconnected.status == "active"
    assert reconnected.id in harness.world.credentials
    assert untouched.status == "revoked"


async def test_a_replayed_deletion_request_does_not_erase_an_account_reconnected_after_it_was_issued(
    harness: CallbackHarness,
) -> None:
    reconnected = add_account(harness.world, "facebook")
    reconnected.last_validated_at = EPOCH + timedelta(minutes=5)

    receipt = await harness.service.delete_data(CallbackSource.META, META_REQUEST, None)

    assert reconnected.status == "active"
    assert reconnected.id in harness.world.credentials
    assert reconnected.handle == "@facebook"
    status = await harness.service.deletion_status(receipt.confirmation_code)
    assert status.accounts_removed == 0


async def test_a_platform_without_a_configured_secret_answers_not_configured() -> None:
    unconfigured = make_callback_harness(secrets={CallbackSource.THREADS: [THREADS_SECRET]})

    with pytest.raises(PlatformNotConfiguredError):
        await unconfigured.service.deauthorize(CallbackSource.META, META_REQUEST, None)
