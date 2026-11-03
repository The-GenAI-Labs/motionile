from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import pytest
from httpx import AsyncClient
from tests.fakes.platforms.google import BLOGGER_SCOPE, YOUTUBE_READ_SCOPE, YOUTUBE_UPLOAD_SCOPE
from tests.fakes.platforms.meta import InstagramAccount, Page
from tests.fakes.platforms.oauth import Consent
from tests.fakes.platforms.wire import Req
from tests.fakes.platforms.world import PlatformWorld
from tests.integration.publishing.conftest import PublishingApi
from tests.integration.test_auth import csrf

from motionile.modules.publishing.domain import Platform

OAUTH_PLATFORMS = [
    Platform.YOUTUBE,
    Platform.BLOGGER,
    Platform.LINKEDIN,
    Platform.INSTAGRAM,
    Platform.FACEBOOK,
    Platform.THREADS,
    Platform.X,
    Platform.TIKTOK,
]


def expected_external_id(world: PlatformWorld, platform: Platform) -> str:
    return {
        Platform.YOUTUBE: world.google.users["google-user"].channels[0].id,
        Platform.BLOGGER: world.google.users["google-user"].blogs[0].id,
        Platform.LINKEDIN: "member-1001",
        Platform.INSTAGRAM: "1780001",
        Platform.FACEBOOK: "1100001",
        Platform.THREADS: "threads-user-1",
        Platform.X: "x-user-1",
        Platform.TIKTOK: "tiktok-open-1",
    }[platform]


async def start(client: AsyncClient, platform: Platform, variant: str = "default") -> str:
    response = await client.post(
        f"/v1/publishing/oauth/{platform.value}/start", json={"variant": variant}, headers=csrf(client)
    )
    assert response.status_code == 200, response.text
    return str(response.json()["authorizationUrl"])


async def callback(client: AsyncClient, platform: Platform, consent: Consent) -> dict[str, str]:
    response = await client.get(
        f"/v1/publishing/oauth/{platform.value}/callback", params={"code": consent.code, "state": consent.state}
    )
    assert response.status_code == 302, response.text
    return {name: values[0] for name, values in parse_qs(urlsplit(response.headers["location"]).query).items()}


async def connect(
    api: PublishingApi, platform: Platform, *, variant: str = "default", subject: str | None = None
) -> dict[str, str]:
    url = await start(api.primary, platform, variant)
    consent = api.world.authorize(platform, url, subject=subject, pages=variant == "pages")
    return await callback(api.primary, platform, consent)


def account_id(item: dict[str, Any]) -> UUID:
    return UUID(str(item["id"]))


async def listed(client: AsyncClient) -> list[dict[str, Any]]:
    response = await client.get("/v1/publishing/accounts")
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


@pytest.mark.parametrize("platform", OAUTH_PLATFORMS, ids=lambda platform: platform.value)
async def test_an_oauth_platform_connects_through_its_authorization_flow(
    api: PublishingApi, platform: Platform
) -> None:
    result = await connect(api, platform)

    accounts = await listed(api.primary)
    assert result == {"result": "connected", "platform": platform.value}
    assert [(item["platform"], item["status"], item["externalAccountId"]) for item in accounts] == [
        (platform.value, "active", expected_external_id(api.world, platform))
    ]


@pytest.mark.parametrize("platform", OAUTH_PLATFORMS, ids=lambda platform: platform.value)
async def test_the_authorization_request_carries_state_the_redirect_uri_and_pkce_where_required(
    api: PublishingApi, platform: Platform
) -> None:
    url = await start(api.primary, platform)

    query = parse_qs(urlsplit(url).query)
    assert len(query["state"][0]) >= 32
    assert query["redirect_uri"] == [f"https://api.motionile.test/v1/publishing/oauth/{platform.value}/callback"]
    assert ("code_challenge" in query) == (platform in {Platform.YOUTUBE, Platform.BLOGGER, Platform.X})


async def test_a_second_callback_with_the_same_state_is_refused(api: PublishingApi) -> None:
    url = await start(api.primary, Platform.YOUTUBE)
    consent = api.world.authorize(Platform.YOUTUBE, url)
    first = await callback(api.primary, Platform.YOUTUBE, consent)

    replay = await callback(api.primary, Platform.YOUTUBE, consent)

    assert first["result"] == "connected"
    assert replay == {"result": "failed", "platform": "youtube", "code": "oauth_state_invalid"}
    assert len(await listed(api.primary)) == 1


async def test_a_state_issued_to_one_user_is_refused_for_another_user_and_is_then_spent(api: PublishingApi) -> None:
    url = await start(api.primary, Platform.X)
    consent = api.world.authorize(Platform.X, url)

    stolen = await callback(api.other, Platform.X, consent)
    owner = await callback(api.primary, Platform.X, consent)

    assert stolen == {"result": "failed", "platform": "x", "code": "oauth_state_invalid"}
    assert owner == {"result": "failed", "platform": "x", "code": "oauth_state_invalid"}
    assert await listed(api.primary) == []
    assert await listed(api.other) == []


async def test_a_state_started_for_one_platform_is_refused_on_another_platform(api: PublishingApi) -> None:
    url = await start(api.primary, Platform.YOUTUBE)
    consent = api.world.authorize(Platform.YOUTUBE, url)

    crossed = await callback(api.primary, Platform.BLOGGER, consent)

    assert crossed == {"result": "failed", "platform": "blogger", "code": "oauth_state_invalid"}


async def test_a_denied_authorization_comes_back_as_denied_and_stores_nothing(api: PublishingApi) -> None:
    await start(api.primary, Platform.LINKEDIN)

    response = await api.primary.get(
        "/v1/publishing/oauth/linkedin/callback", params={"error": "user_cancelled_authorize"}
    )

    assert response.status_code == 302
    assert parse_qs(urlsplit(response.headers["location"]).query)["result"] == ["denied"]
    assert await listed(api.primary) == []


async def test_a_callback_without_a_session_reports_unauthenticated(api: PublishingApi) -> None:
    url = await start(api.primary, Platform.THREADS)
    consent = api.world.authorize(Platform.THREADS, url)

    outcome = await callback(api.anonymous, Platform.THREADS, consent)

    assert outcome == {"result": "failed", "platform": "threads", "code": "unauthenticated"}


async def test_starting_an_authorization_requires_the_csrf_token(api: PublishingApi) -> None:
    response = await api.primary.post("/v1/publishing/oauth/youtube/start", json={"variant": "default"})

    assert response.status_code in {401, 403}


async def test_facebook_and_instagram_exchange_the_short_lived_code_for_a_long_lived_token(
    api: PublishingApi,
) -> None:
    await connect(api, Platform.FACEBOOK)
    await connect(api, Platform.INSTAGRAM)

    assert len(api.world.graph.exchanged) == 2
    assert len(set(api.world.graph.exchanged)) == 2


async def test_threads_stores_the_long_lived_token_it_received_from_the_exchange(api: PublishingApi) -> None:
    await connect(api, Platform.THREADS)

    account = (await listed(api.primary))[0]
    assert len(api.world.threads.exchanged) == 1
    loaded = await api.accounts.runtime_context(api.primary_id, account_id(account))
    assert loaded.context.tokens.access_token.get_secret_value() == api.world.threads.exchanged[0]
    assert loaded.context.tokens.expires_at is not None
    assert (loaded.context.tokens.expires_at - api.clock.now()).days >= 59


async def test_facebook_stores_the_page_token_not_the_user_token(api: PublishingApi) -> None:
    await connect(api, Platform.FACEBOOK)

    account = (await listed(api.primary))[0]
    loaded = await api.accounts.runtime_context(api.primary_id, account_id(account))
    token = loaded.context.tokens.access_token.get_secret_value()
    assert token in api.world.graph.page_tokens
    assert api.world.graph.page_tokens[token].extra["page"] == "1100001"
    assert loaded.context.account_type == "page"


async def test_instagram_without_a_professional_account_is_rejected_with_an_explanation(
    api: PublishingApi,
) -> None:
    api.world.graph.add_user("fb-personal", [Page("2200002", "Personal Page")])

    outcome = await connect(api, Platform.INSTAGRAM, subject="fb-personal")

    assert outcome == {"result": "failed", "platform": "instagram", "code": "instagram_professional_required"}
    assert await listed(api.primary) == []


async def test_facebook_without_a_page_that_can_create_content_is_rejected(api: PublishingApi) -> None:
    api.world.graph.add_user("fb-viewer", [Page("3300003", "Read Only Page", tasks=["ANALYZE"])])

    outcome = await connect(api, Platform.FACEBOOK, subject="fb-viewer")

    assert outcome == {"result": "failed", "platform": "facebook", "code": "facebook_page_required"}


async def test_a_missing_permission_is_reported_and_nothing_is_stored(api: PublishingApi) -> None:
    url = await start(api.primary, Platform.FACEBOOK)
    consent = api.world.authorize(Platform.FACEBOOK, url, granted=("pages_show_list",))

    refused = await callback(api.primary, Platform.FACEBOOK, consent)

    assert refused == {"result": "failed", "platform": "facebook", "code": "permissions_missing"}
    assert await listed(api.primary) == []


async def test_youtube_refuses_a_grant_that_misses_or_adds_scopes(api: PublishingApi) -> None:
    url = await start(api.primary, Platform.YOUTUBE)
    short = api.world.authorize(Platform.YOUTUBE, url, granted=(YOUTUBE_UPLOAD_SCOPE,))
    missing = await callback(api.primary, Platform.YOUTUBE, short)
    url = await start(api.primary, Platform.YOUTUBE)
    wide = api.world.authorize(Platform.YOUTUBE, url, granted=(YOUTUBE_UPLOAD_SCOPE, YOUTUBE_READ_SCOPE, BLOGGER_SCOPE))

    extra = await callback(api.primary, Platform.YOUTUBE, wide)

    assert missing["code"] == "youtube_scopes_missing"
    assert extra["code"] == "youtube_scopes_unexpected"
    assert await listed(api.primary) == []


async def test_connecting_youtube_never_grants_blogger_and_the_reverse(api: PublishingApi) -> None:
    await connect(api, Platform.YOUTUBE)
    await connect(api, Platform.BLOGGER)

    grants = [grant.scopes for grant in api.world.google.credentials.grants.values()]
    assert sorted(grants) == sorted([(YOUTUBE_UPLOAD_SCOPE, YOUTUBE_READ_SCOPE), (BLOGGER_SCOPE,)])
    accounts = {item["platform"]: item["scopes"] for item in await listed(api.primary)}
    assert BLOGGER_SCOPE not in accounts["youtube"]
    assert accounts["blogger"] == [BLOGGER_SCOPE]
    youtube_token = next(
        token for token, grant in api.world.google.credentials.grants.items() if BLOGGER_SCOPE not in grant.scopes
    )
    refusal = api.world.google.authenticated(bearer_request(youtube_token), BLOGGER_SCOPE)
    assert isinstance(refusal, httpx.Response)
    assert refusal.status_code == 403


def bearer_request(token: str) -> Req:
    return Req("GET", "www.googleapis.com", "/", (), {"authorization": f"Bearer {token}"}, b"")


async def selection_flow(
    api: PublishingApi, platform: Platform, *, variant: str = "default", subject: str | None = None
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    url = await start(api.primary, platform, variant)
    consent = api.world.authorize(platform, url, subject=subject, pages=variant == "pages")
    outcome = await callback(api.primary, platform, consent)
    assert outcome["result"] == "selection", outcome
    response = await api.primary.get(f"/v1/publishing/selections/{outcome['selection']}")
    assert response.status_code == 200, response.text
    return outcome, list(response.json()["candidates"])


async def two_accounts(api: PublishingApi, platform: Platform) -> str:
    if platform is Platform.FACEBOOK:
        api.world.graph.add_user(
            "fb-two",
            [Page("5500001", "First Page"), Page("5500002", "Second Page")],
        )
        return "fb-two"
    if platform is Platform.YOUTUBE:
        api.world.google.add_user("google-two", channels=2)
        return "google-two"
    if platform is Platform.BLOGGER:
        api.world.google.add_user("google-blogs", blogs=2)
        return "google-blogs"
    api.world.linkedin.add_member("member-two", organizations=[("6601", "Alpha Org"), ("6602", "Beta Org")])
    return "member-two"


@pytest.mark.parametrize(
    ("platform", "variant"),
    [
        (Platform.FACEBOOK, "default"),
        (Platform.YOUTUBE, "default"),
        (Platform.BLOGGER, "default"),
        (Platform.LINKEDIN, "pages"),
    ],
    ids=["facebook-pages", "youtube-channels", "blogger-blogs", "linkedin-organizations"],
)
async def test_a_platform_returning_several_accounts_asks_the_user_to_choose_one(
    api: PublishingApi, platform: Platform, variant: str
) -> None:
    subject = await two_accounts(api, platform)

    outcome, candidates = await selection_flow(api, platform, variant=variant, subject=subject)

    assert len(candidates) == 2
    chosen = str(candidates[1]["externalAccountId"])
    response = await api.primary.post(
        f"/v1/publishing/selections/{outcome['selection']}",
        json={"externalAccountIds": [chosen]},
        headers=csrf(api.primary),
    )
    assert response.status_code == 201, response.text
    accounts = await listed(api.primary)
    assert [(item["platform"], item["externalAccountId"]) for item in accounts] == [(platform.value, chosen)]
    again = await api.primary.post(
        f"/v1/publishing/selections/{outcome['selection']}",
        json={"externalAccountIds": [chosen]},
        headers=csrf(api.primary),
    )
    assert again.status_code == 404


async def test_a_selection_is_private_to_the_user_it_was_created_for(api: PublishingApi) -> None:
    subject = await two_accounts(api, Platform.FACEBOOK)
    outcome, candidates = await selection_flow(api, Platform.FACEBOOK, subject=subject)

    read = await api.other.get(f"/v1/publishing/selections/{outcome['selection']}")
    choose = await api.other.post(
        f"/v1/publishing/selections/{outcome['selection']}",
        json={"externalAccountIds": [str(candidates[0]["externalAccountId"])]},
        headers=csrf(api.other),
    )

    assert read.status_code == 404
    assert choose.status_code == 404
    assert await listed(api.other) == []


async def test_choosing_an_account_the_platform_did_not_offer_is_refused(api: PublishingApi) -> None:
    subject = await two_accounts(api, Platform.FACEBOOK)
    outcome, _ = await selection_flow(api, Platform.FACEBOOK, subject=subject)

    response = await api.primary.post(
        f"/v1/publishing/selections/{outcome['selection']}",
        json={"externalAccountIds": ["9999999"]},
        headers=csrf(api.primary),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "selection_invalid"
    assert await listed(api.primary) == []


async def test_a_linkedin_member_without_pages_cannot_connect_the_pages_variant(api: PublishingApi) -> None:
    api.world.linkedin.add_member("member-solo")

    outcome = await connect(api, Platform.LINKEDIN, variant="pages", subject="member-solo")

    assert outcome == {"result": "failed", "platform": "linkedin", "code": "linkedin_no_pages"}


async def test_an_instagram_account_added_to_a_second_page_is_listed_once(api: PublishingApi) -> None:
    api.world.graph.add_user(
        "fb-ig",
        [
            Page("7100001", "Brand Page", instagram=InstagramAccount("8100001", "brand_ig")),
            Page("7100002", "Brand Page Two", instagram=InstagramAccount("8100001", "brand_ig")),
        ],
    )

    outcome = await connect(api, Platform.INSTAGRAM, subject="fb-ig")

    assert outcome["result"] == "connected"
    assert [item["externalAccountId"] for item in await listed(api.primary)] == ["8100001"]
