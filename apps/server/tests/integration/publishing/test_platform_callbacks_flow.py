from urllib.parse import urlencode
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from pydantic import SecretStr
from tests.fakes.platform_callbacks import payload_for, sign_request
from tests.fakes.platforms.meta import APP_SECRET, THREADS_APP_SECRET
from tests.integration.publishing.conftest import PublishingApi

from motionile.modules.publishing.domain import Platform

META_USER = "fb-user-1"
THREADS_USER = "threads-user-1"
FORM = {"content-type": "application/x-www-form-urlencoded"}


def signed(api: PublishingApi, user_id: str, secret: str, *, tamper: bool = False) -> str:
    payload = payload_for(user_id, issued_at=int(api.clock.now().timestamp()))
    return sign_request(payload, SecretStr(secret), tamper=tamper)


async def post_signed(client: AsyncClient, path: str, value: str) -> Response:
    return await client.post(
        f"/v1/publishing/callbacks/{path}", content=urlencode({"signed_request": value}), headers=FORM
    )


async def connected(api: PublishingApi) -> dict[Platform, UUID]:
    found: dict[Platform, UUID] = {}
    for platform in (Platform.FACEBOOK, Platform.INSTAGRAM, Platform.THREADS):
        found[platform] = (await api.rig.connect(platform, user_id=api.primary_id)).id
    return found


async def statuses(api: PublishingApi) -> dict[str, str]:
    rows = await api.rig.rows("SELECT platform, status FROM connected_accounts ORDER BY platform")
    return {row["platform"]: row["status"] for row in rows}


async def credential_count(api: PublishingApi) -> int:
    return int(await api.rig.scalar("SELECT count(*) FROM account_credentials"))


async def test_a_valid_meta_deauthorization_revokes_facebook_and_instagram_and_leaves_threads(
    api: PublishingApi,
) -> None:
    await connected(api)

    response = await post_signed(api.anonymous, "meta/deauthorize", signed(api, META_USER, APP_SECRET))

    assert response.status_code == 200, response.text
    assert response.json() == {"status": "processed"}
    assert await statuses(api) == {"facebook": "revoked", "instagram": "revoked", "threads": "active"}
    assert await credential_count(api) == 1
    assert sorted(event.platform for event in api.rig.events) == ["facebook", "instagram"]
    reasons = await api.rig.rows("SELECT DISTINCT last_error FROM connected_accounts WHERE status = 'revoked'")
    assert reasons == [{"last_error": "platform_deauthorized"}]


async def test_a_valid_meta_data_deletion_scrubs_the_accounts_and_returns_a_status_page_for_the_code(
    api: PublishingApi,
) -> None:
    await connected(api)

    response = await post_signed(api.anonymous, "meta/data-deletion", signed(api, META_USER, APP_SECRET))

    body = response.json()
    assert response.status_code == 200, response.text
    assert set(body) == {"url", "confirmation_code"}
    assert body["url"].endswith(f"/legal/data-deletion?code={body['confirmation_code']}")
    assert await statuses(api) == {"facebook": "disconnected", "instagram": "disconnected", "threads": "active"}
    scrubbed = await api.rig.rows(
        "SELECT handle, display_name, avatar_url, provider_user_id FROM connected_accounts "
        "WHERE status = 'disconnected'"
    )
    assert scrubbed == [{"handle": None, "display_name": None, "avatar_url": None, "provider_user_id": None}] * 2
    status = await api.anonymous.get(f"/v1/publishing/callbacks/data-deletion/{body['confirmation_code']}")
    assert status.status_code == 200
    assert (status.json()["status"], status.json()["source"], status.json()["accountsRemoved"]) == (
        "completed",
        "meta",
        2,
    )
    assert META_USER not in status.text


async def test_the_threads_callbacks_are_verified_with_the_threads_secret(api: PublishingApi) -> None:
    await connected(api)

    wrong_secret = await post_signed(api.anonymous, "threads/uninstall", signed(api, THREADS_USER, APP_SECRET))
    uninstall = await post_signed(api.anonymous, "threads/uninstall", signed(api, THREADS_USER, THREADS_APP_SECRET))
    deletion = await post_signed(api.anonymous, "threads/delete", signed(api, THREADS_USER, THREADS_APP_SECRET))

    assert wrong_secret.status_code == 401
    assert uninstall.status_code == 200
    assert deletion.status_code == 200
    assert set(deletion.json()) == {"url", "confirmation_code"}
    assert await statuses(api) == {"facebook": "active", "instagram": "active", "threads": "disconnected"}


async def test_a_threads_delete_receipt_is_readable_by_its_code_and_names_threads_as_the_source(
    api: PublishingApi,
) -> None:
    await connected(api)

    receipt = await post_signed(api.anonymous, "threads/delete", signed(api, THREADS_USER, THREADS_APP_SECRET))

    body = receipt.json()
    assert receipt.status_code == 200, receipt.text
    assert set(body) == {"url", "confirmation_code"}
    assert body["url"].endswith(f"/legal/data-deletion?code={body['confirmation_code']}")
    status = await api.anonymous.get(f"/v1/publishing/callbacks/data-deletion/{body['confirmation_code']}")
    assert status.status_code == 200, status.text
    assert (status.json()["status"], status.json()["source"], status.json()["accountsRemoved"]) == (
        "completed",
        "threads",
        1,
    )
    assert status.json()["confirmationCode"] == body["confirmation_code"]


async def test_two_deletion_requests_keep_separate_codes_and_sources(api: PublishingApi) -> None:
    await connected(api)

    meta = (await post_signed(api.anonymous, "meta/data-deletion", signed(api, META_USER, APP_SECRET))).json()
    threads = (await post_signed(api.anonymous, "threads/delete", signed(api, THREADS_USER, THREADS_APP_SECRET))).json()

    assert meta["confirmation_code"] != threads["confirmation_code"]
    sources = {}
    for name, body in (("meta", meta), ("threads", threads)):
        status = await api.anonymous.get(f"/v1/publishing/callbacks/data-deletion/{body['confirmation_code']}")
        assert status.status_code == 200, status.text
        sources[name] = status.json()["source"]
    assert sources == {"meta": "meta", "threads": "threads"}


@pytest.mark.parametrize("path", ["meta/deauthorize", "meta/data-deletion"])
async def test_a_tampered_signature_is_refused_and_changes_nothing(api: PublishingApi, path: str) -> None:
    await connected(api)

    response = await post_signed(api.anonymous, path, signed(api, META_USER, APP_SECRET, tamper=True))

    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert await statuses(api) == {"facebook": "active", "instagram": "active", "threads": "active"}
    assert await credential_count(api) == 3
    assert api.rig.events == []


@pytest.mark.parametrize("path", ["meta/deauthorize", "meta/data-deletion"])
async def test_a_request_signed_with_another_secret_is_refused(api: PublishingApi, path: str) -> None:
    await connected(api)

    response = await post_signed(api.anonymous, path, signed(api, META_USER, "some-other-apps-secret-value"))

    assert response.status_code == 401
    assert await credential_count(api) == 3


async def test_a_stale_signed_request_is_refused(api: PublishingApi) -> None:
    await connected(api)
    stale = sign_request(
        payload_for(META_USER, issued_at=int(api.clock.now().timestamp()) - 3 * 86_400), SecretStr(APP_SECRET)
    )

    response = await post_signed(api.anonymous, "meta/deauthorize", stale)

    assert response.status_code == 401
    assert await statuses(api) == {"facebook": "active", "instagram": "active", "threads": "active"}


async def test_malformed_missing_duplicated_and_oversized_bodies_are_rejected(api: PublishingApi) -> None:
    valid = signed(api, META_USER, APP_SECRET)

    malformed = await post_signed(api.anonymous, "meta/deauthorize", "not-a-signed-request")
    missing = await api.anonymous.post("/v1/publishing/callbacks/meta/deauthorize", content=b"other=1", headers=FORM)
    duplicated = await api.anonymous.post(
        "/v1/publishing/callbacks/meta/deauthorize",
        content=urlencode([("signed_request", valid), ("signed_request", valid)]),
        headers=FORM,
    )
    oversized = await api.anonymous.post(
        "/v1/publishing/callbacks/meta/deauthorize", content=b"signed_request=" + b"a" * 20_000, headers=FORM
    )

    assert malformed.status_code == 401
    assert missing.status_code == 400
    assert duplicated.status_code == 400
    assert oversized.status_code == 413


async def test_a_signed_request_for_a_user_without_accounts_is_acknowledged_without_changes(
    api: PublishingApi,
) -> None:
    await connected(api)

    response = await post_signed(api.anonymous, "meta/deauthorize", signed(api, "unknown-user-77", APP_SECRET))

    assert response.status_code == 200
    assert await statuses(api) == {"facebook": "active", "instagram": "active", "threads": "active"}


async def test_the_deletion_status_page_answers_unknown_and_malformed_codes_without_leaking(
    api: PublishingApi,
) -> None:
    unknown = await api.anonymous.get(f"/v1/publishing/callbacks/data-deletion/{'0' * 32}")
    malformed = await api.anonymous.get("/v1/publishing/callbacks/data-deletion/no")

    assert unknown.status_code == 404
    assert malformed.status_code == 422


async def test_neither_the_audit_trail_nor_the_receipt_of_a_deletion_holds_the_platform_user_or_a_token(
    api: PublishingApi,
) -> None:
    await connected(api)

    response = await post_signed(api.anonymous, "meta/data-deletion", signed(api, META_USER, APP_SECRET))

    audit = await api.rig.rows("SELECT row_to_json(a)::text AS body FROM audit_log a WHERE action LIKE 'publishing.%'")
    haystack = " ".join(row["body"] for row in audit) + response.text
    assert META_USER not in haystack
    assert [secret for secret in api.world.secrets() if secret in haystack] == []
