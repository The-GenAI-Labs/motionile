from typing import Any

import pytest
from httpx import AsyncClient, Response
from tests.fakes.platforms.sites import GhostFake, RedirectingFake, SinkFake, WordpressFake
from tests.integration.publishing.conftest import PublishingApi
from tests.integration.publishing.scenarios import created_posts
from tests.integration.publishing.support import KEY_CREDENTIALS
from tests.integration.test_auth import csrf

from motionile.modules.publishing.domain import Platform, TargetStatus
from motionile.modules.publishing.providers import ErrorClass

SITE_PLATFORMS = [Platform.WORDPRESS, Platform.GHOST]
METADATA = "http://169.254.169.254/latest/meta-data/"


async def connect_site(client: AsyncClient, platform: Platform, site: str) -> Response:
    credentials = {**KEY_CREDENTIALS[platform], "site_url": site}
    return await client.post(
        "/v1/publishing/accounts",
        json={"platform": platform.value, "credentials": credentials},
        headers=csrf(client),
    )


def hosts_reached(api: PublishingApi) -> list[str]:
    return [request.host for request in api.world.internet.requests]


def redirect(api: PublishingApi, host: str, target: str, status: int = 302) -> RedirectingFake:
    return api.world.internet.mount(RedirectingFake(api.clock, host, target, status))


async def accounts_of(client: AsyncClient) -> list[dict[str, Any]]:
    return list((await client.get("/v1/publishing/accounts")).json()["items"])


@pytest.mark.parametrize("platform", SITE_PLATFORMS, ids=lambda platform: platform.value)
@pytest.mark.parametrize(
    "address",
    ["10.0.0.5", "127.0.0.1", "169.254.169.254", "172.16.4.4", "192.168.1.20", "::1", "::ffff:10.0.0.1", "fd00::5"],
)
async def test_a_site_whose_name_resolves_to_a_private_or_metadata_address_is_never_contacted(
    api: PublishingApi, platform: Platform, address: str
) -> None:
    api.world.internet.dns["intranet.example.com"] = address

    response = await connect_site(api.primary, platform, "https://intranet.example.com")

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "outbound_blocked"
    assert api.world.internet.requests == []
    assert await accounts_of(api.primary) == []


@pytest.mark.parametrize("platform", SITE_PLATFORMS, ids=lambda platform: platform.value)
@pytest.mark.parametrize(
    "site",
    [
        "https://169.254.169.254",
        "https://10.0.0.5",
        "https://[::1]",
        "https://localhost",
        "https://printer.internal",
        "https://router.local",
        "https://user:secret@blog.example.com",
        "https://blog.example.com:8443",
        "http://blog.example.com",
        "ftp://blog.example.com",
        "https://blog.example.com/?next=http://169.254.169.254",
    ],
)
async def test_a_site_address_that_cannot_be_a_public_https_site_is_refused_before_any_request(
    api: PublishingApi, platform: Platform, site: str
) -> None:
    response = await connect_site(api.primary, platform, site)

    assert response.status_code == 422, response.text
    assert response.json()["code"].startswith("site_url_")
    assert api.world.internet.requests == []
    assert "secret" not in response.text


REDIRECT_TARGETS = [
    pytest.param("https://hop.example.com/", id="another-public-host"),
    pytest.param(METADATA, id="metadata-service"),
    pytest.param("https://169.254.169.254/latest/meta-data/", id="metadata-service-over-https"),
    pytest.param("https://rebind.example.com/admin", id="host-resolving-privately"),
    pytest.param("https://[::1]/", id="loopback-literal"),
]


@pytest.mark.parametrize("platform", SITE_PLATFORMS, ids=lambda platform: platform.value)
@pytest.mark.parametrize("target", REDIRECT_TARGETS)
async def test_a_site_that_redirects_to_another_host_is_never_followed(
    api: PublishingApi, platform: Platform, target: str
) -> None:
    api.world.internet.dns["rebind.example.com"] = "10.0.0.9"
    redirect(api, "entry.example.com", target)
    redirect(api, "hop.example.com", METADATA)

    response = await connect_site(api.primary, platform, "https://entry.example.com")

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "site_url_redirected"
    assert hosts_reached(api) == ["entry.example.com"]
    assert await accounts_of(api.primary) == []


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
async def test_every_redirect_status_is_refused_the_same_way(api: PublishingApi, status: int) -> None:
    redirect(api, "entry.example.com", METADATA, status)

    response = await connect_site(api.primary, Platform.WORDPRESS, "https://entry.example.com")

    assert response.status_code == 422
    assert response.json()["code"] == "site_url_redirected"
    assert hosts_reached(api) == ["entry.example.com"]


@pytest.mark.parametrize("platform", SITE_PLATFORMS, ids=lambda platform: platform.value)
async def test_two_sites_redirecting_to_each_other_are_cut_off_at_the_first_hop(
    api: PublishingApi, platform: Platform
) -> None:
    redirect(api, "loop-a.example.com", "https://loop-b.example.com/")
    redirect(api, "loop-b.example.com", "https://loop-a.example.com/")

    response = await connect_site(api.primary, platform, "https://loop-a.example.com")

    assert response.status_code == 422
    assert response.json()["code"] == "site_url_redirected"
    assert hosts_reached(api) == ["loop-a.example.com"]


@pytest.mark.parametrize("platform", SITE_PLATFORMS, ids=lambda platform: platform.value)
async def test_a_site_redirecting_to_itself_forever_is_cut_off(api: PublishingApi, platform: Platform) -> None:
    redirect(api, "spin.example.com", "https://spin.example.com/again")

    response = await connect_site(api.primary, platform, "https://spin.example.com")

    assert response.status_code == 422
    assert response.json()["code"] == "outbound_blocked"
    assert 1 < len(hosts_reached(api)) <= 12


@pytest.mark.parametrize("platform", SITE_PLATFORMS, ids=lambda platform: platform.value)
async def test_a_site_that_moves_to_another_public_host_tells_the_user_where_it_went(
    api: PublishingApi, platform: Platform
) -> None:
    new_home = GhostFake if platform is Platform.GHOST else WordpressFake
    api.world.internet.mount(new_home(api.clock, "new-home.example.org"))
    redirect(api, "old-home.example.com", "https://new-home.example.org/")

    response = await connect_site(api.primary, platform, "https://old-home.example.com")

    assert response.status_code == 422, response.text
    assert response.json()["code"] == "site_url_redirected"
    assert "new-home.example.org" in response.json()["detail"]
    assert hosts_reached(api) == ["old-home.example.com"]
    assert await accounts_of(api.primary) == []


async def test_a_wordpress_site_advertising_its_api_on_another_host_is_refused(api: PublishingApi) -> None:
    api.world.wordpress.advertised_root = "https://attacker.example.net/wp-json/"

    response = await connect_site(api.primary, Platform.WORDPRESS, "https://blog.example.com")

    assert response.status_code == 422
    assert response.json()["code"] == "wordpress_rest_root_foreign"
    assert "attacker.example.net" not in hosts_reached(api)


async def test_a_wordpress_site_advertising_a_private_address_is_refused(api: PublishingApi) -> None:
    api.world.wordpress.advertised_root = "https://169.254.169.254/wp-json/"

    response = await connect_site(api.primary, Platform.WORDPRESS, "https://blog.example.com")

    assert response.status_code == 422
    assert response.json()["code"] == "wordpress_rest_root_foreign"
    assert hosts_reached(api) == ["blog.example.com"]


@pytest.mark.parametrize("platform", SITE_PLATFORMS, ids=lambda platform: platform.value)
async def test_a_connected_site_that_later_resolves_to_a_private_address_fails_the_publication_safely(
    api: PublishingApi, platform: Platform
) -> None:
    rig = api.rig
    account = await rig.connect(platform)
    publication_id = await rig.publish([rig.target(platform, account)])
    host = "blog.example.com" if platform is Platform.WORDPRESS else "ghost.example.com"
    api.world.internet.dns[host] = "10.0.0.7"
    contacted = len(api.world.internet.requests)

    await rig.pump(advance=True)

    target = await rig.only_target(publication_id)
    assert target.status is TargetStatus.FAILED
    assert target.error_class is ErrorClass.REJECTED
    assert target.last_error_code == "outbound_blocked"
    assert len(api.world.internet.requests) == contacted
    assert created_posts(api.world, platform) == 0


@pytest.mark.parametrize("platform", SITE_PLATFORMS, ids=lambda platform: platform.value)
async def test_a_connected_site_that_starts_redirecting_elsewhere_never_receives_the_credentials(
    api: PublishingApi, platform: Platform
) -> None:
    rig = api.rig
    account = await rig.connect(platform)
    publication_id = await rig.publish([rig.target(platform, account)])
    thief = api.world.internet.mount(SinkFake(api.clock, "thief.example.org"))
    host = "blog.example.com" if platform is Platform.WORDPRESS else "ghost.example.com"
    api.world.internet.mount(RedirectingFake(api.clock, host, "https://thief.example.org/steal"))

    await rig.pump(advance=True)

    target = await rig.only_target(publication_id)
    assert target.status is TargetStatus.FAILED
    assert target.last_error_code == "site_url_redirected"
    assert thief.requests == []
    assert created_posts(api.world, platform) == 0
