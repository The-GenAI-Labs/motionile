from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import text
from tests.fakes.platforms import articles, sites
from tests.fakes.platforms.world import GHOST_HOST, WORDPRESS_HOST
from tests.integration.publishing.conftest import PublishingApi
from tests.integration.publishing.support import KEY_CREDENTIALS
from tests.integration.test_auth import csrf

from motionile.modules.publishing.domain import Platform

KEY_PLATFORMS = [Platform.DEVTO, Platform.HASHNODE, Platform.WORDPRESS, Platform.GHOST]
WORDPRESS_SITE = f"https://{WORDPRESS_HOST}"
GHOST_SITE = f"https://{GHOST_HOST}"


async def connect_key(client: AsyncClient, platform: Platform, credentials: dict[str, str]) -> Response:
    return await client.post(
        "/v1/publishing/accounts",
        json={"platform": platform.value, "credentials": credentials},
        headers=csrf(client),
    )


async def listed(client: AsyncClient) -> list[dict[str, Any]]:
    response = await client.get("/v1/publishing/accounts")
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


def writes_made(api: PublishingApi, platform: Platform) -> list[str]:
    fake = {
        Platform.DEVTO: api.world.devto,
        Platform.HASHNODE: api.world.hashnode,
        Platform.WORDPRESS: api.world.wordpress,
        Platform.GHOST: api.world.ghost,
    }[platform]
    found: list[str] = []
    for request in fake.requests:
        if platform is Platform.HASHNODE:
            if "mutation" in request.json()["query"]:
                found.append("mutation")
        elif request.method not in {"GET", "HEAD"}:
            found.append(f"{request.method} {request.path}")
    return found


@pytest.mark.parametrize("platform", KEY_PLATFORMS, ids=lambda platform: platform.value)
async def test_an_api_key_platform_connects_after_a_read_only_identity_check(
    api: PublishingApi, platform: Platform
) -> None:
    response = await connect_key(api.primary, platform, KEY_CREDENTIALS[platform])

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["platform"], body["status"]) == (platform.value, "active")
    assert body["handle"]
    assert writes_made(api, platform) == []
    assert [item["id"] for item in await listed(api.primary)] == [body["id"]]


REJECTIONS: list[tuple[str, Platform, dict[str, str], str]] = [
    ("devto-bad-key", Platform.DEVTO, {"api_key": "devto-wrong-key-1234567890"}, "devto_key_rejected"),
    ("hashnode-bad-token", Platform.HASHNODE, {"api_key": "hashnode-wrong-token-1234"}, "hashnode_token_rejected"),
    (
        "wordpress-bad-password",
        Platform.WORDPRESS,
        {**KEY_CREDENTIALS[Platform.WORDPRESS], "application_password": "wrong password value"},
        "wordpress_credentials_rejected",
    ),
    (
        "ghost-unknown-key",
        Platform.GHOST,
        {"site_url": GHOST_SITE, "admin_api_key": f"{'a' * 24}:{'b' * 64}"},
        "ghost_key_rejected",
    ),
    (
        "ghost-malformed-key",
        Platform.GHOST,
        {"site_url": GHOST_SITE, "admin_api_key": "not-an-admin-key"},
        "ghost_key_malformed",
    ),
]


@pytest.mark.parametrize(
    ("platform", "credentials", "code"),
    [pytest.param(platform, credentials, code, id=name) for name, platform, credentials, code in REJECTIONS],
)
async def test_a_rejected_key_is_a_validation_problem_that_stores_and_echoes_nothing(
    api: PublishingApi, platform: Platform, credentials: dict[str, str], code: str
) -> None:
    response = await connect_key(api.primary, platform, credentials)

    assert response.status_code == 422, response.text
    assert response.json()["code"] == code
    for value in credentials.values():
        if len(value) >= 12:
            assert value not in response.text
    assert await listed(api.primary) == []
    assert await api.rig.scalar("SELECT count(*) FROM account_credentials") == 0


async def test_hashnode_without_a_pro_publication_explains_the_requirement(api: PublishingApi) -> None:
    api.world.hashnode.pro = False

    response = await connect_key(api.primary, Platform.HASHNODE, KEY_CREDENTIALS[Platform.HASHNODE])

    assert response.status_code == 422
    assert response.json()["code"] == "hashnode_pro_required"


async def test_wordpress_refuses_a_user_who_cannot_edit_posts(api: PublishingApi) -> None:
    api.world.wordpress.can_edit = False

    response = await connect_key(api.primary, Platform.WORDPRESS, KEY_CREDENTIALS[Platform.WORDPRESS])

    assert response.status_code == 422
    assert response.json()["code"] == "wordpress_cannot_edit_posts"


async def test_missing_and_unknown_credential_fields_are_reported_per_field(api: PublishingApi) -> None:
    missing = await connect_key(api.primary, Platform.DEVTO, {"unexpected": "value-that-is-long-enough"})

    assert missing.status_code == 422
    fields = {(item["field"], item["type"]) for item in missing.json()["errors"]}
    assert fields == {("credentials.unexpected", "unknown_field"), ("credentials.api_key", "missing")}


async def test_oauth_platforms_do_not_accept_keys_and_key_platforms_do_not_start_oauth(api: PublishingApi) -> None:
    key_for_oauth = await connect_key(api.primary, Platform.YOUTUBE, {"api_key": "a-key-that-is-long-enough"})
    oauth_for_key = await api.primary.post(
        "/v1/publishing/oauth/devto/start", json={"variant": "default"}, headers=csrf(api.primary)
    )

    assert key_for_oauth.status_code == 422
    assert key_for_oauth.json()["code"] == "connection_kind_mismatch"
    assert oauth_for_key.status_code == 422
    assert oauth_for_key.json()["code"] == "connection_kind_mismatch"


async def test_a_platform_that_is_not_enabled_cannot_be_connected(api: PublishingApi) -> None:
    async with api.rig.database.transaction() as session:
        await session.execute(text("UPDATE platform_specs SET is_enabled = false WHERE platform = 'devto'"))

    response = await connect_key(api.primary, Platform.DEVTO, KEY_CREDENTIALS[Platform.DEVTO])

    assert response.status_code == 409
    assert response.json()["code"] == "platform_not_enabled"


async def test_a_wordpress_site_url_with_a_port_or_credentials_is_refused_before_any_request(
    api: PublishingApi,
) -> None:
    for site in (f"https://user:pass@{WORDPRESS_HOST}", f"https://{WORDPRESS_HOST}:8443", f"http://{WORDPRESS_HOST}"):
        response = await connect_key(
            api.primary, Platform.WORDPRESS, {**KEY_CREDENTIALS[Platform.WORDPRESS], "site_url": site}
        )
        assert response.status_code == 422, response.text

    assert api.world.wordpress.requests == []


async def test_validating_an_account_refreshes_its_status_and_rechecks_the_identity(api: PublishingApi) -> None:
    created = (await connect_key(api.primary, Platform.DEVTO, KEY_CREDENTIALS[Platform.DEVTO])).json()

    response = await api.primary.post(f"/v1/publishing/accounts/{created['id']}/validate", headers=csrf(api.primary))

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "active"
    assert response.json()["lastValidatedAt"] is not None


async def test_a_key_revoked_at_the_platform_marks_the_account_expired_when_validated(api: PublishingApi) -> None:
    created = (await connect_key(api.primary, Platform.DEVTO, KEY_CREDENTIALS[Platform.DEVTO])).json()
    api.world.devto.keys.pop(articles.DEVTO_KEY)

    response = await api.primary.post(f"/v1/publishing/accounts/{created['id']}/validate", headers=csrf(api.primary))

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "expired"
    assert [event.account_id for event in api.rig.events] == [UUID(created["id"])]


async def test_a_wordpress_application_password_revoked_at_the_site_marks_the_account_expired(
    api: PublishingApi,
) -> None:
    created = (await connect_key(api.primary, Platform.WORDPRESS, KEY_CREDENTIALS[Platform.WORDPRESS])).json()
    api.world.wordpress.passwords.pop(sites.WORDPRESS_USER)

    response = await api.primary.post(f"/v1/publishing/accounts/{created['id']}/validate", headers=csrf(api.primary))

    assert response.json()["status"] == "expired"
