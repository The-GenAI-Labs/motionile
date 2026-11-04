from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from tests.fakes.platforms.google import OP_EXCHANGE
from tests.fakes.platforms.wire import respond
from tests.integration.publishing.conftest import PublishingApi
from tests.integration.publishing.support import PublishingRig
from tests.integration.test_auth import csrf

from motionile.modules.publishing import CredentialsUnreadableError, vault_for
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.vault import SealedCredentials

ALL_PLATFORMS = list(Platform)


async def connect_everything(rig: PublishingRig, user_id: UUID | None = None) -> dict[Platform, UUID]:
    connected: dict[Platform, UUID] = {}
    for platform in ALL_PLATFORMS:
        connected[platform] = (await rig.connect(platform, user_id=user_id)).id
    return connected


def leaked(text: str, secrets: list[str]) -> list[str]:
    return [secret for secret in secrets if secret in text]


async def sealed_credentials(rig: PublishingRig, account_id: UUID) -> SealedCredentials:
    row = (
        await rig.rows(
            "SELECT ciphertext, nonce, key_version FROM account_credentials WHERE connected_account_id = :id",
            id=account_id,
        )
    )[0]
    return SealedCredentials(bytes(row["ciphertext"]), bytes(row["nonce"]), row["key_version"])


async def test_credentials_are_sealed_in_the_database_for_every_platform(rig: PublishingRig) -> None:
    connected = await connect_everything(rig)

    rows = await rig.rows("SELECT connected_account_id, ciphertext, nonce, key_version FROM account_credentials")
    secrets = rig.world.secrets()
    assert {row["connected_account_id"] for row in rows} == set(connected.values())
    for row in rows:
        blob = bytes(row["ciphertext"])
        assert len(blob) > 16
        assert len(bytes(row["nonce"])) == 12
        assert [secret for secret in secrets if secret.encode() in blob] == []
    dump = await rig.rows(
        "SELECT row_to_json(t)::text AS body FROM connected_accounts t "
        "UNION ALL SELECT row_to_json(t)::text FROM audit_log t"
    )
    assert leaked(" ".join(row["body"] for row in dump), secrets) == []


async def test_sealed_credentials_open_back_to_the_token_the_platform_issued(rig: PublishingRig) -> None:
    connected = await connect_everything(rig)
    vault = vault_for(rig.resources)

    for platform, account_id in connected.items():
        tokens = vault.open(account_id, await sealed_credentials(rig, account_id))
        assert tokens.access_token.get_secret_value() in rig.world.secrets(), platform


async def test_a_credential_cannot_be_opened_under_another_accounts_identity(rig: PublishingRig) -> None:
    first = await rig.connect(Platform.DEVTO)
    second = await rig.connect(Platform.HASHNODE)
    vault = vault_for(rig.resources)

    with pytest.raises(CredentialsUnreadableError):
        vault.open(second.id, await sealed_credentials(rig, first.id))


async def test_no_account_endpoint_ever_returns_a_credential(api: PublishingApi) -> None:
    connected = await connect_everything(api.rig, api.primary_id)
    secrets = api.world.secrets()
    bodies: list[str] = []

    for path in (
        "/v1/publishing/accounts",
        "/v1/publishing/accounts?includeDisconnected=true",
        "/v1/publishing/connection-forms",
        "/v1/publishing/platforms",
    ):
        response = await api.primary.get(path)
        assert response.status_code == 200, path
        bodies.append(response.text)
    for account_id in connected.values():
        response = await api.primary.post(f"/v1/publishing/accounts/{account_id}/validate", headers=csrf(api.primary))
        assert response.status_code == 200, response.text
        bodies.append(response.text)

    assert leaked(" ".join(bodies), secrets) == []
    assert "ciphertext" not in " ".join(bodies)
    assert "accessToken" not in " ".join(bodies)


REVOKING = [Platform.YOUTUBE, Platform.X, Platform.TIKTOK]
NOT_REVOKING = [Platform.LINKEDIN, Platform.FACEBOOK, Platform.THREADS, Platform.DEVTO, Platform.WORDPRESS]


def is_revoked_at_platform(rig: PublishingRig, platform: Platform, access_token: str) -> bool:
    credentials = {
        Platform.YOUTUBE: rig.world.google.credentials,
        Platform.X: rig.world.x.credentials,
        Platform.TIKTOK: rig.world.tiktok.credentials,
    }[platform]
    return credentials.lookup(access_token) is None


async def disconnect(api: PublishingApi, platform: Platform) -> tuple[UUID, str, Any]:
    account = await api.rig.connect(platform, user_id=api.primary_id)
    loaded = await api.accounts.runtime_context(api.primary_id, account.id)
    token = loaded.context.tokens.access_token.get_secret_value()
    response = await api.primary.delete(f"/v1/publishing/accounts/{account.id}", headers=csrf(api.primary))
    assert response.status_code == 204, response.text
    return account.id, token, response


@pytest.mark.parametrize("platform", REVOKING, ids=lambda platform: platform.value)
async def test_disconnecting_revokes_the_token_at_the_platform_and_deletes_the_credentials(
    api: PublishingApi, platform: Platform
) -> None:
    account_id, token, _ = await disconnect(api, platform)

    assert is_revoked_at_platform(api.rig, platform, token)
    assert (
        await api.rig.scalar("SELECT count(*) FROM account_credentials WHERE connected_account_id = :id", id=account_id)
        == 0
    )
    audit = await api.rig.rows(
        "SELECT metadata ->> 'revoked_at_platform' AS revoked FROM audit_log "
        "WHERE action = 'publishing.account_disconnected'"
    )
    assert audit == [{"revoked": "true"}]


@pytest.mark.parametrize("platform", NOT_REVOKING, ids=lambda platform: platform.value)
async def test_disconnecting_a_platform_without_a_revoke_call_still_deletes_the_credentials(
    api: PublishingApi, platform: Platform
) -> None:
    account_id, _, _ = await disconnect(api, platform)

    assert (
        await api.rig.scalar("SELECT count(*) FROM account_credentials WHERE connected_account_id = :id", id=account_id)
        == 0
    )
    audit = await api.rig.rows(
        "SELECT metadata ->> 'revoked_at_platform' AS revoked FROM audit_log "
        "WHERE action = 'publishing.account_disconnected'"
    )
    assert audit == [{"revoked": "false"}]


async def test_a_disconnected_account_leaves_the_list_but_keeps_its_history(api: PublishingApi) -> None:
    account_id, _, _ = await disconnect(api, Platform.DEVTO)

    default = await api.primary.get("/v1/publishing/accounts")
    with_history = await api.primary.get("/v1/publishing/accounts?includeDisconnected=true")

    assert default.json()["items"] == []
    assert [(item["id"], item["status"]) for item in with_history.json()["items"]] == [
        (str(account_id), "disconnected")
    ]


async def test_disconnecting_twice_is_harmless(api: PublishingApi) -> None:
    account_id, _, _ = await disconnect(api, Platform.DEVTO)

    again = await api.primary.delete(f"/v1/publishing/accounts/{account_id}", headers=csrf(api.primary))

    assert again.status_code == 204


async def test_another_user_can_neither_disconnect_nor_validate_nor_list_an_account(api: PublishingApi) -> None:
    account = await api.rig.connect(Platform.DEVTO, user_id=api.primary_id)

    disconnected = await api.other.delete(f"/v1/publishing/accounts/{account.id}", headers=csrf(api.other))
    validated = await api.other.post(f"/v1/publishing/accounts/{account.id}/validate", headers=csrf(api.other))
    listing = await api.other.get("/v1/publishing/accounts")

    assert disconnected.status_code == 404
    assert validated.status_code == 404
    assert listing.json()["items"] == []
    assert await api.rig.scalar("SELECT count(*) FROM account_credentials") == 1


async def test_validating_a_disconnected_account_is_refused(api: PublishingApi) -> None:
    account_id, _, _ = await disconnect(api, Platform.DEVTO)

    response = await api.primary.post(f"/v1/publishing/accounts/{account_id}/validate", headers=csrf(api.primary))

    assert response.status_code == 409


async def test_the_periodic_refresh_renews_tokens_that_are_about_to_expire(rig: PublishingRig) -> None:
    account = await rig.connect(Platform.X)
    before = (await rig.accounts.runtime_context(rig.owner, account.id)).context.tokens
    rig.clock.advance(timedelta(minutes=100))

    report = await rig.accounts.refresh_due_accounts()

    after = (await rig.accounts.runtime_context(rig.owner, account.id)).context.tokens
    assert (report.refreshed, report.failed, report.expired) == (1, 0, 0)
    assert after.access_token.get_secret_value() != before.access_token.get_secret_value()
    assert after.refresh_token is not None
    assert before.refresh_token is not None
    assert after.refresh_token.get_secret_value() != before.refresh_token.get_secret_value()
    assert rig.world.x.credentials.lookup(after.access_token.get_secret_value()) is not None


async def test_a_refresh_the_platform_refuses_marks_the_account_expired_and_asks_to_reconnect(
    rig: PublishingRig,
) -> None:
    account = await rig.connect(Platform.YOUTUBE)
    rig.world.google.credentials.revoke_subject("google-user")
    for grant in rig.world.google.credentials.by_refresh.values():
        grant.revoked = True
    rig.clock.advance(timedelta(minutes=100))

    report = await rig.accounts.refresh_due_accounts()

    status = await rig.scalar("SELECT status FROM connected_accounts WHERE id = :id", id=account.id)
    assert (report.refreshed, report.expired) == (0, 1)
    assert status == "expired"
    assert [(event.account_id, event.status) for event in rig.events] == [(account.id, "expired")]


async def test_a_transient_refresh_failure_keeps_the_account_and_counts_the_failure(rig: PublishingRig) -> None:
    account = await rig.connect(Platform.YOUTUBE)
    rig.world.google.faults.inject(OP_EXCHANGE, respond(503, {"error": "backend_error"}))
    rig.clock.advance(timedelta(minutes=100))

    report = await rig.accounts.refresh_due_accounts()

    row = (await rig.rows("SELECT status, refresh_failures FROM connected_accounts WHERE id = :id", id=account.id))[0]
    assert (report.refreshed, report.failed, report.expired) == (0, 1, 0)
    assert (row["status"], row["refresh_failures"]) == ("active", 1)
