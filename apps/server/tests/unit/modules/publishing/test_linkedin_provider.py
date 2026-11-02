from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from tests.fakes.social_http import (
    ACCESS_VALUE,
    CLIENT_VALUE,
    NOW,
    REDIRECT_URI,
    REFRESH_VALUE,
    TARGET_ID,
    FakeHttp,
    MemoryStream,
    RecordedRequest,
    RecordingSink,
    Sleeps,
    config_for_tests,
    context_for_tests,
    empty_reply,
    fixed_clock,
    json_reply,
)

from motionile.core.http.safe_client import OutboundRequestBlockedError
from motionile.modules.publishing import Platform
from motionile.modules.publishing.providers import (
    AccountContext,
    AuthorizationRequest,
    ConnectRequest,
    ErrorClass,
    MediaSource,
    PostState,
    ProviderCallError,
    ProviderRejectedError,
    PublishRequest,
    Stage,
    StatusQuery,
    UploadHandle,
    provider_registry,
)
from motionile.modules.publishing.providers.linkedin import (
    LINKEDIN_VERSION,
    RESERVED_CHARACTERS,
    LinkedInProvider,
    compose_commentary,
    escape_commentary,
)

API = "https://api.linkedin.com"
WWW = "https://www.linkedin.com"
UPLOAD = f"{WWW}/dms-uploads/C5505AQH/uploadedVideo"
VIDEO_URN = "urn:li:video:C5505AQH-oV1qvnFtKA"
PART_SIZES = (30_000, 30_000, 30_000, 20_000)
VIDEO_BYTES = bytes((index * 7) % 251 for index in range(sum(PART_SIZES)))
MEMBER = "abc123"
ORGANIZATION = "9876"
SCOPES = ("openid", "profile", "w_member_social")
PAGE_SCOPES = ("rw_organization_admin", "w_organization_social", "r_organization_social")
HOSTS = ("api.linkedin.com", "www.linkedin.com")


def build(fake: FakeHttp, *, api_version: str | None = None) -> tuple[LinkedInProvider, Sleeps]:
    provider = LinkedInProvider(config_for_tests(Platform.LINKEDIN, api_version=api_version), fake.client(HOSTS))
    provider.clock = fixed_clock()
    sleeps = Sleeps()
    provider.sleep = sleeps
    return provider, sleeps


def member_context(**overrides: Any) -> AccountContext:
    return context_for_tests(MEMBER, account_type="member", scopes=SCOPES, **overrides)


def organization_context() -> AccountContext:
    return context_for_tests(ORGANIZATION, account_type="organization", scopes=PAGE_SCOPES)


def video_source(stream: MemoryStream | None = None, **overrides: Any) -> MediaSource:
    values: dict[str, Any] = {
        "content_type": "video/mp4",
        "size_bytes": len(VIDEO_BYTES),
        "stream": stream or MemoryStream(VIDEO_BYTES),
        "duration_ms": 45_000,
    }
    values.update(overrides)
    return MediaSource(**values)


def publish_request(video: MediaSource | None = None, **overrides: Any) -> PublishRequest:
    values: dict[str, Any] = {
        "target_id": TARGET_ID,
        "title": "Why the sky is blue",
        "caption": "A short explainer (with #hashtags) and_underscores",
        "hashtags": ("sky", "#science fun!"),
        "video": video or video_source(),
        "settings": {"visibility": "PUBLIC"},
    }
    values.update(overrides)
    return PublishRequest(**values)


def instructions() -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    first = 0
    for index, size in enumerate(PART_SIZES):
        last = first + size - 1
        result.append({"uploadUrl": f"{UPLOAD}?part={index}&sau=signed", "firstByte": first, "lastByte": last})
        first = last + 1
    return result


def initialize_reply(**overrides: Any) -> httpx.Response:
    value: dict[str, Any] = {
        "uploadUrlsExpireAt": int((NOW + timedelta(days=30)).timestamp() * 1000),
        "video": VIDEO_URN,
        "uploadInstructions": instructions(),
        "uploadToken": "",
    }
    value.update(overrides)
    return json_reply(200, {"value": value})


def etag_reply(index: int) -> httpx.Response:
    return empty_reply(200, {"etag": f'"/ambry/part-{index}.bin"'})


def etag_by_part(request: RecordedRequest) -> httpx.Response:
    return etag_reply(int(request.query["part"]))


def script_happy_upload(fake: FakeHttp, *video_replies: httpx.Response) -> None:
    fake.on("POST", f"{API}/rest/videos?action=initializeUpload", initialize_reply())
    fake.on("PUT", UPLOAD, etag_by_part)
    fake.on("POST", f"{API}/rest/videos?action=finalizeUpload", empty_reply(200))
    fake.on(
        "GET",
        f"{API}/rest/videos/urn%3Ali%3Avideo%3A",
        *(video_replies or (json_reply(200, {"status": "PROCESSING"}), json_reply(200, {"status": "AVAILABLE"}))),
    )


def test_the_provider_registers_itself_and_declares_hosts_variants_and_no_revoke() -> None:
    descriptor = provider_registry.descriptor(Platform.LINKEDIN)

    assert provider_registry.has(Platform.LINKEDIN)
    assert descriptor.allowed_hosts == HOSTS
    assert descriptor.variants == ("default", "pages")
    assert descriptor.selects_account
    assert not descriptor.revocable
    assert not descriptor.uses_pkce


def test_the_authorization_url_carries_the_scopes_state_and_no_pkce_challenge() -> None:
    provider, _ = build(FakeHttp())

    url = provider.authorization_url(
        AuthorizationRequest(state="state-1", redirect_uri=REDIRECT_URI, scopes=SCOPES, code_challenge=None)
    )

    parts = urlsplit(url)
    query = parse_qs(parts.query)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == f"{WWW}/oauth/v2/authorization"
    assert query["client_id"] == ["client-id-1"]
    assert query["state"] == ["state-1"]
    assert query["scope"] == ["openid profile w_member_social"]
    assert query["response_type"] == ["code"]
    assert "code_challenge" not in query
    assert "scope=openid%20profile%20w_member_social" in url


async def test_connecting_a_member_exchanges_the_code_and_reads_the_identity_from_userinfo() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{WWW}/oauth/v2/accessToken",
        json_reply(
            200,
            {"access_token": ACCESS_VALUE, "expires_in": 5_184_000, "scope": "openid,profile,w_member_social"},
        ),
    )
    fake.on(
        "GET",
        f"{API}/v2/userinfo",
        json_reply(200, {"sub": MEMBER, "name": "Asha Rao", "picture": "https://media.licdn.com/a.jpg"}),
    )
    provider, _ = build(fake)

    result = await provider.connect(ConnectRequest(scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI))

    (draft,) = result.accounts
    assert draft.identity.external_id == MEMBER
    assert draft.identity.display_name == "Asha Rao"
    assert draft.identity.avatar_url == "https://media.licdn.com/a.jpg"
    assert draft.identity.account_type == "member"
    assert draft.identity.metadata == {"authorUrn": f"urn:li:person:{MEMBER}"}
    assert draft.tokens.refresh_token is None
    assert draft.tokens.expires_at == NOW + timedelta(seconds=5_184_000)
    assert draft.tokens.scopes == SCOPES
    exchange = fake.calls("POST", f"{WWW}/oauth/v2/accessToken")[0]
    assert exchange.form == {
        "grant_type": "authorization_code",
        "code": "code-1",
        "redirect_uri": REDIRECT_URI,
        "client_id": "client-id-1",
        "client_secret": CLIENT_VALUE,
    }
    assert fake.calls("GET", f"{API}/v2/userinfo")[0].headers["authorization"] == f"Bearer {ACCESS_VALUE}"


async def test_the_default_sixty_day_lifetime_applies_when_the_answer_has_no_expiry() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{WWW}/oauth/v2/accessToken", json_reply(200, {"access_token": ACCESS_VALUE}))
    fake.on("GET", f"{API}/v2/userinfo", json_reply(200, {"sub": MEMBER}))
    provider, _ = build(fake)

    result = await provider.connect(ConnectRequest(scopes=(), code="code-1", redirect_uri=REDIRECT_URI))

    assert result.accounts[0].tokens.expires_at == NOW + timedelta(days=60)
    assert result.accounts[0].identity.avatar_url is None


async def test_a_member_who_denied_the_posting_scope_is_rejected() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{WWW}/oauth/v2/accessToken",
        json_reply(200, {"access_token": ACCESS_VALUE, "expires_in": 100, "scope": "openid,profile"}),
    )
    provider, _ = build(fake)

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(ConnectRequest(scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI))

    assert raised.value.code == "linkedin_scopes_missing"


async def test_a_failed_code_exchange_is_classified_without_leaking_the_secret() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{WWW}/oauth/v2/accessToken",
        json_reply(400, {"error": "invalid_request", "error_description": f"bad code for {CLIENT_VALUE}"}),
    )
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.connect(ConnectRequest(scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI))

    classified = provider.classify_error(raised.value, Stage.CONNECT)
    assert classified.error_class is ErrorClass.VALIDATION
    assert not classified.ambiguous
    assert CLIENT_VALUE not in classified.message
    assert CLIENT_VALUE not in str(raised.value)


async def test_connecting_pages_lists_administered_organizations_with_versioned_headers() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{WWW}/oauth/v2/accessToken",
        json_reply(200, {"access_token": ACCESS_VALUE, "expires_in": 5_184_000, "scope": ",".join(PAGE_SCOPES)}),
    )
    fake.on(
        "GET",
        f"{API}/rest/organizationAcls",
        json_reply(
            200,
            {
                "elements": [
                    {"organization": "urn:li:organization:9876", "role": "ADMINISTRATOR", "state": "APPROVED"},
                    {"organization": "urn:li:organization:5555", "role": "ADMINISTRATOR", "state": "APPROVED"},
                    {"organization": "urn:li:organization:9876", "role": "ADMINISTRATOR", "state": "APPROVED"},
                    {"organization": "urn:li:organization:not-a-number"},
                ]
            },
        ),
    )
    fake.on(
        "GET",
        f"{API}/rest/organizations/9876",
        json_reply(200, {"localizedName": "Motionile Labs", "vanityName": "motionile-labs"}),
    )
    fake.on("GET", f"{API}/rest/organizations/5555", httpx.Response(403, json={"code": "ACCESS_DENIED"}))
    provider, _ = build(fake)

    result = await provider.connect(
        ConnectRequest(variant="pages", scopes=PAGE_SCOPES, code="code-1", redirect_uri=REDIRECT_URI)
    )

    named, anonymous = (draft.identity for draft in result.accounts)
    assert (named.external_id, named.handle, named.display_name) == (ORGANIZATION, "motionile-labs", "Motionile Labs")
    assert named.account_type == "organization"
    assert named.metadata == {"authorUrn": "urn:li:organization:9876"}
    assert (anonymous.external_id, anonymous.display_name) == ("5555", "LinkedIn page 5555")
    listing = fake.calls("GET", f"{API}/rest/organizationAcls")[0]
    assert listing.headers["linkedin-version"] == LINKEDIN_VERSION == "202610"
    assert listing.headers["x-restli-protocol-version"] == "2.0.0"
    assert listing.query["q"] == "roleAssignee"
    assert listing.query["role"] == "ADMINISTRATOR"
    assert listing.query["state"] == "APPROVED"
    assert fake.calls("GET", f"{API}/v2/userinfo") == []


async def test_connecting_pages_without_any_administered_page_is_rejected() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{WWW}/oauth/v2/accessToken",
        json_reply(200, {"access_token": ACCESS_VALUE, "expires_in": 100, "scope": ",".join(PAGE_SCOPES)}),
    )
    fake.on("GET", f"{API}/rest/organizationAcls", json_reply(200, {"elements": []}))
    provider, _ = build(fake)

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(
            ConnectRequest(variant="pages", scopes=PAGE_SCOPES, code="code-1", redirect_uri=REDIRECT_URI)
        )

    assert raised.value.code == "linkedin_no_pages"


async def test_the_api_version_can_be_overridden_through_the_provider_config() -> None:
    fake = FakeHttp()
    fake.on("GET", f"{API}/rest/organizationAcls", json_reply(200, {"elements": []}))
    provider, _ = build(fake, api_version="202611")

    with pytest.raises(ProviderRejectedError):
        await provider.validate(organization_context())

    assert fake.requests[0].headers["linkedin-version"] == "202611"


async def test_self_serve_tokens_cannot_be_refreshed_and_the_failure_is_a_classified_auth_outcome() -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.refresh(member_context())

    classified = provider.classify_error(raised.value, Stage.REFRESH)
    assert classified.error_class is ErrorClass.AUTH
    assert classified.code == "reconnect_required"
    assert not classified.ambiguous
    assert fake.requests == []


async def test_a_partner_app_refresh_reuses_the_non_rotating_refresh_token() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{WWW}/oauth/v2/accessToken",
        json_reply(200, {"access_token": "new-access-token-1234567890", "expires_in": 5_184_000}),
    )
    provider, _ = build(fake)

    refreshed = await provider.refresh(member_context(refresh_value=REFRESH_VALUE))

    assert refreshed.access_token.get_secret_value() == "new-access-token-1234567890"
    assert refreshed.refresh_token is not None
    assert refreshed.refresh_token.get_secret_value() == REFRESH_VALUE
    assert refreshed.scopes == SCOPES
    assert refreshed.expires_at == NOW + timedelta(seconds=5_184_000)
    assert fake.requests[0].form["grant_type"] == "refresh_token"


async def test_a_revoked_partner_refresh_token_is_an_auth_failure() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{WWW}/oauth/v2/accessToken",
        json_reply(400, {"error": "invalid_request", "error_description": "The provided refresh token is invalid"}),
    )
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.refresh(member_context(refresh_value=REFRESH_VALUE))

    assert provider.classify_error(raised.value, Stage.REFRESH).error_class is ErrorClass.VALIDATION


async def test_validating_a_member_and_an_organization() -> None:
    fake = FakeHttp()
    fake.on("GET", f"{API}/v2/userinfo", json_reply(200, {"sub": MEMBER, "name": "Asha Rao"}))
    fake.on(
        "GET",
        f"{API}/rest/organizationAcls",
        json_reply(200, {"elements": [{"organization": "urn:li:organization:9876"}]}),
    )
    fake.on("GET", f"{API}/rest/organizations/9876", json_reply(200, {"localizedName": "Motionile Labs"}))
    provider, _ = build(fake)

    member = await provider.validate(member_context())
    organization = await provider.validate(organization_context())

    assert member.identity.display_name == "Asha Rao"
    assert organization.identity.display_name == "Motionile Labs"
    stale = context_for_tests("1111", account_type="organization", scopes=PAGE_SCOPES)
    with pytest.raises(ProviderRejectedError):
        await provider.validate(stale)


async def test_an_unauthorized_validation_is_classified_as_an_auth_failure() -> None:
    fake = FakeHttp()
    fake.on("GET", f"{API}/v2/userinfo", json_reply(401, {"code": "REVOKED_ACCESS_VALUE", "message": "revoked"}))
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.validate(member_context())

    assert provider.classify_error(raised.value, Stage.VALIDATE).error_class is ErrorClass.AUTH


async def test_limits_report_the_video_bounds_visibility_and_that_refresh_is_unavailable() -> None:
    provider, _ = build(FakeHttp())

    member = await provider.limits(member_context())
    organization = await provider.limits(organization_context())

    assert member.max_duration_ms == 1_800_000
    assert member.max_size_bytes == 500_000_000
    assert member.privacy_options == ("PUBLIC", "CONNECTIONS", "LOGGED_IN")
    assert organization.privacy_options == ("PUBLIC", "LOGGED_IN")
    assert member.details["refreshSupported"] is False
    assert member.details["apiVersion"] == "202610"


@pytest.mark.parametrize(
    ("overrides", "needle"),
    [
        ({"settings": {}}, "visibility"),
        ({"settings": {"visibility": "CONTAINER"}}, "visibility"),
        ({"caption": "x" * 3_001, "hashtags": ()}, "longer"),
        ({"title": "t" * 201}, "title"),
        ({"video": None}, "video"),
    ],
)
async def test_invalid_posts_are_refused_before_any_request(overrides: dict[str, Any], needle: str) -> None:
    fake = FakeHttp()
    provider, _ = build(fake)
    request = publish_request(**overrides)
    if overrides.get("video", 1) is None:
        request = PublishRequest(target_id=TARGET_ID, caption="hi", settings={"visibility": "PUBLIC"})

    with pytest.raises(ProviderCallError) as raised:
        await provider.prepare(member_context(), request)

    assert needle in raised.value.message.lower()
    assert provider.classify_error(raised.value, Stage.PREPARE).error_class is ErrorClass.VALIDATION
    assert fake.requests == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"content_type": "video/quicktime"},
        {"size_bytes": 1_000},
        {"size_bytes": 500_000_001},
        {"duration_ms": 1_000},
        {"duration_ms": 31 * 60 * 1000},
    ],
)
async def test_videos_outside_the_documented_bounds_are_refused(overrides: dict[str, Any]) -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError):
        await provider.prepare(member_context(), publish_request(video_source(**overrides)))

    assert fake.requests == []


async def test_prepare_initializes_the_upload_for_the_owner() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/rest/videos?action=initializeUpload", initialize_reply())
    provider, _ = build(fake)

    handle = await provider.prepare(member_context(), publish_request())

    sent = fake.requests[0]
    assert sent.json() == {
        "initializeUploadRequest": {
            "owner": f"urn:li:person:{MEMBER}",
            "fileSizeBytes": len(VIDEO_BYTES),
            "uploadCaptions": False,
            "uploadThumbnail": False,
        }
    }
    assert sent.headers["authorization"] == f"Bearer {ACCESS_VALUE}"
    assert sent.headers["linkedin-version"] == "202610"
    assert sent.headers["x-restli-protocol-version"] == "2.0.0"
    assert sent.headers["content-type"] == "application/json"
    assert handle.state["video"] == VIDEO_URN
    assert handle.state["etags"] == []
    assert handle.completed is False


async def test_organization_uploads_use_the_organization_as_owner() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/rest/videos?action=initializeUpload", initialize_reply())
    provider, _ = build(fake)

    await provider.prepare(organization_context(), publish_request())

    assert fake.requests[0].json()["initializeUploadRequest"]["owner"] == "urn:li:organization:9876"


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://www.linkedin.com/dms-uploads/x",
        "https://evil.example.com/dms-uploads/x",
        "https://www.linkedin.com/other/x",
        "https://www.linkedin.com.evil.example/dms-uploads/x",
    ],
)
async def test_upload_locations_outside_the_linkedin_upload_path_are_refused(bad_url: str) -> None:
    fake = FakeHttp()
    bad = instructions()
    bad[0]["uploadUrl"] = bad_url
    fake.on("POST", f"{API}/rest/videos?action=initializeUpload", initialize_reply(uploadInstructions=bad))
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError):
        await provider.prepare(member_context(), publish_request())


async def test_parts_are_uploaded_in_order_with_their_etags_collected_for_the_finalize_call() -> None:
    fake = FakeHttp()
    script_happy_upload(fake)
    provider, sleeps = build(fake)
    sink = RecordingSink()
    request = publish_request()
    handle = await provider.prepare(member_context(), request)

    done = await provider.upload(member_context(), handle, request, sink)

    puts = fake.calls("PUT")
    assert [len(put.body) for put in puts] == list(PART_SIZES)
    assert b"".join(put.body for put in puts) == VIDEO_BYTES
    assert all("authorization" not in put.headers for put in puts)
    assert all(put.headers["content-type"] == "application/octet-stream" for put in puts)
    finalize = fake.calls("POST", f"{API}/rest/videos?action=finalizeUpload")[0]
    assert finalize.json() == {
        "finalizeUploadRequest": {
            "video": VIDEO_URN,
            "uploadToken": "",
            "uploadedPartIds": [f"/ambry/part-{index}.bin" for index in range(4)],
        }
    }
    assert done.completed
    assert done.state["available"] is True
    assert done.bytes_sent == len(VIDEO_BYTES)
    assert sleeps.delays == [3.0]
    assert [len(saved.state["etags"]) for saved in sink.saved if isinstance(saved.state["etags"], list)][:4] == [
        1,
        2,
        3,
        4,
    ]


async def test_an_interrupted_upload_resumes_at_the_first_unconfirmed_part() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/rest/videos?action=initializeUpload", initialize_reply())
    fake.on(
        "PUT",
        UPLOAD,
        lambda request: (
            (_ for _ in ()).throw(httpx.ReadTimeout("slow")) if request.query["part"] == "2" else etag_by_part(request)
        ),
    )
    provider, _ = build(fake)
    sink = RecordingSink()
    request = publish_request()
    handle = await provider.prepare(member_context(), request)

    with pytest.raises(httpx.ReadTimeout):
        await provider.upload(member_context(), handle, request, sink)

    checkpoint = sink.saved[-1]
    assert checkpoint.state["etags"] == ["/ambry/part-0.bin", "/ambry/part-1.bin"]
    assert checkpoint.bytes_sent == PART_SIZES[0] + PART_SIZES[1]

    resumed = FakeHttp()
    script_happy_upload(resumed)
    second, _ = build(resumed)
    stream = MemoryStream(VIDEO_BYTES)
    resumed_request = publish_request(video_source(stream))
    done = await second.upload(member_context(), checkpoint, resumed_request, sink)

    assert [put.query["part"] for put in resumed.calls("PUT")] == ["2", "3"]
    assert stream.offsets == [60_000, 90_000]
    assert resumed.calls("POST", f"{API}/rest/videos?action=initializeUpload") == []
    finalize = resumed.calls("POST", f"{API}/rest/videos?action=finalizeUpload")[0].json()
    assert len(finalize["finalizeUploadRequest"]["uploadedPartIds"]) == 4
    assert done.completed


async def test_a_part_answer_without_an_etag_is_transient_and_keeps_earlier_parts() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/rest/videos?action=initializeUpload", initialize_reply())
    fake.on(
        "PUT",
        UPLOAD,
        lambda request: empty_reply(200) if request.query["part"] == "1" else etag_by_part(request),
    )
    provider, _ = build(fake)
    sink = RecordingSink()
    request = publish_request()
    handle = await provider.prepare(member_context(), request)

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(member_context(), handle, request, sink)

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert classified.error_class is ErrorClass.TRANSIENT
    assert classified.code == "etag_missing"
    assert sink.saved[-1].state["etags"] == ["/ambry/part-0.bin"]


async def test_expired_upload_locations_restart_the_upload_once_from_a_new_video() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{API}/rest/videos?action=initializeUpload",
        initialize_reply(),
        initialize_reply(video="urn:li:video:SECOND"),
    )
    attempts: list[str] = []

    def put(request: RecordedRequest) -> httpx.Response:
        attempts.append(request.query["part"])
        if len(attempts) == 1:
            return httpx.Response(401, json={"code": "EXPIRED_UPLOAD_URL"})
        return etag_by_part(request)

    fake.on("PUT", UPLOAD, put)
    fake.on("POST", f"{API}/rest/videos?action=finalizeUpload", empty_reply(200))
    fake.on("GET", f"{API}/rest/videos/", json_reply(200, {"status": "AVAILABLE"}))
    provider, _ = build(fake)
    sink = RecordingSink()
    request = publish_request()
    handle = await provider.prepare(member_context(), request)

    done = await provider.upload(member_context(), handle, request, sink)

    assert done.state["video"] == "urn:li:video:SECOND"
    assert len(fake.calls("POST", f"{API}/rest/videos?action=initializeUpload")) == 2
    assert attempts == ["0", "0", "1", "2", "3"]
    finalize = fake.calls("POST", f"{API}/rest/videos?action=finalizeUpload")[0].json()
    assert finalize["finalizeUploadRequest"]["video"] == "urn:li:video:SECOND"


async def test_upload_locations_that_expired_before_the_upload_started_are_renewed_first() -> None:
    fake = FakeHttp()
    stale = int((NOW - timedelta(minutes=1)).timestamp() * 1000)
    fake.on(
        "POST",
        f"{API}/rest/videos?action=initializeUpload",
        initialize_reply(uploadUrlsExpireAt=stale),
        initialize_reply(video="urn:li:video:FRESH"),
    )
    fake.on("PUT", UPLOAD, etag_by_part)
    fake.on("POST", f"{API}/rest/videos?action=finalizeUpload", empty_reply(200))
    fake.on("GET", f"{API}/rest/videos/", json_reply(200, {"status": "AVAILABLE"}))
    provider, _ = build(fake)
    request = publish_request()
    handle = await provider.prepare(member_context(), request)

    done = await provider.upload(member_context(), handle, request, RecordingSink())

    assert done.state["video"] == "urn:li:video:FRESH"


async def test_processing_failure_is_a_rejection_that_is_not_retried() -> None:
    fake = FakeHttp()
    script_happy_upload(
        fake, json_reply(200, {"status": "PROCESSING_FAILED", "processingFailureReason": "UNSUPPORTED_CODEC"})
    )
    provider, _ = build(fake)
    request = publish_request()
    handle = await provider.prepare(member_context(), request)

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(member_context(), handle, request, RecordingSink())

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert classified.error_class is ErrorClass.REJECTED
    assert classified.code == "media_processing_failed"


async def test_a_video_that_never_becomes_available_is_a_transient_upload_failure() -> None:
    fake = FakeHttp()
    script_happy_upload(fake, json_reply(200, {"status": "PROCESSING"}))
    provider, sleeps = build(fake)
    request = publish_request()
    handle = await provider.prepare(member_context(), request)

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(member_context(), handle, request, RecordingSink())

    assert provider.classify_error(raised.value, Stage.UPLOAD).code == "video_processing_pending"
    assert sleeps.delays == [3.0, 5.0, 8.0, 13.0, 21.0, 30.0]
    assert len(fake.calls("GET", f"{API}/rest/videos/")) == 7


async def test_a_retry_after_an_ambiguous_finalize_checks_the_video_before_finalizing_again() -> None:
    fake = FakeHttp()
    fake.on(
        "GET",
        f"{API}/rest/videos/",
        json_reply(200, {"status": "PROCESSING"}),
        json_reply(200, {"status": "AVAILABLE"}),
    )
    provider, _ = build(fake)
    request = publish_request()
    state: dict[str, Any] = {
        "video": VIDEO_URN,
        "parts": [
            {
                "url": f"{UPLOAD}?part={index}",
                "first": sum(PART_SIZES[:index]),
                "last": sum(PART_SIZES[: index + 1]) - 1,
            }
            for index in range(4)
        ],
        "uploadToken": "",
        "expiresAt": int((NOW + timedelta(days=1)).timestamp() * 1000),
        "size": len(VIDEO_BYTES),
        "etags": [f"e{index}" for index in range(4)],
        "finalizeStarted": True,
        "finalized": False,
        "available": False,
    }

    done = await provider.upload(member_context(), UploadHandle(state=state), request, RecordingSink())

    assert fake.calls("POST") == []
    assert fake.calls("PUT") == []
    assert done.completed


async def test_publishing_posts_the_commentary_with_every_reserved_character_escaped() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/rest/posts", empty_reply(201, {"x-restli-id": "urn:li:share:7000000000000000001"}))
    provider, _ = build(fake)
    handle = UploadHandle(state={"video": VIDEO_URN, "available": True}, completed=True)

    result = await provider.publish(member_context(), handle, publish_request())

    assert result.external_post_id == "urn:li:share:7000000000000000001"
    assert result.external_url == "https://www.linkedin.com/feed/update/urn:li:share:7000000000000000001/"
    (call,) = fake.calls("POST", f"{API}/rest/posts")
    body = call.json()
    assert body["author"] == f"urn:li:person:{MEMBER}"
    assert body["visibility"] == "PUBLIC"
    assert body["lifecycleState"] == "PUBLISHED"
    assert body["isReshareDisabledByAuthor"] is False
    assert body["distribution"] == {
        "feedDistribution": "MAIN_FEED",
        "targetEntities": [],
        "thirdPartyDistributionChannels": [],
    }
    assert body["content"] == {"media": {"id": VIDEO_URN, "title": "Why the sky is blue"}}
    assert body["commentary"] == "A short explainer \\(with \\#hashtags\\) and\\_underscores\n\n#sky #sciencefun"
    assert b"\\\\(with" in call.body
    assert call.headers["linkedin-version"] == "202610"


async def test_organization_posts_use_the_organization_as_author() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/rest/posts", empty_reply(201, {"x-restli-id": "urn:li:ugcPost:1"}))
    provider, _ = build(fake)
    handle = UploadHandle(state={"video": VIDEO_URN, "available": True}, completed=True)

    result = await provider.publish(
        organization_context(), handle, publish_request(settings={"visibility": "LOGGED_IN"})
    )

    body = fake.calls("POST", f"{API}/rest/posts")[0].json()
    assert body["author"] == "urn:li:organization:9876"
    assert body["visibility"] == "LOGGED_IN"
    assert result.external_url == "https://www.linkedin.com/feed/update/urn:li:ugcPost:1/"


async def test_publishing_requires_a_finished_available_upload() -> None:
    provider, _ = build(FakeHttp())

    with pytest.raises(ProviderRejectedError):
        await provider.publish(member_context(), UploadHandle(state={"video": VIDEO_URN}), publish_request())
    with pytest.raises(ProviderRejectedError):
        await provider.publish(
            member_context(), UploadHandle(state={"video": VIDEO_URN}, completed=True), publish_request()
        )


@pytest.mark.parametrize(
    ("reply", "error_class", "ambiguous", "code"),
    [
        (httpx.Response(201), ErrorClass.TRANSIENT, True, "post_id_missing"),
        (httpx.Response(500), ErrorClass.TRANSIENT, True, "platform_transient"),
        (httpx.Response(503), ErrorClass.TRANSIENT, True, "platform_transient"),
        (httpx.Response(504), ErrorClass.TRANSIENT, True, "platform_transient"),
        (httpx.Response(409, json={"code": "CONFLICT"}), ErrorClass.TRANSIENT, True, "write_conflict"),
        (httpx.ReadTimeout("slow"), ErrorClass.TRANSIENT, True, "platform_timeout"),
        (httpx.ConnectError("reset"), ErrorClass.TRANSIENT, True, "platform_unreachable"),
        (httpx.Response(401, json={"code": "EMPTY_ACCESS_TOKEN"}), ErrorClass.AUTH, False, "platform_auth"),
        (httpx.Response(403, json={"code": "ACCESS_DENIED"}), ErrorClass.AUTH, False, "permission_denied"),
        (
            httpx.Response(400, json={"code": "INVALID_VALUE_FOR_FIELD"}),
            ErrorClass.VALIDATION,
            False,
            "invalid_request",
        ),
        (
            httpx.Response(400, json={"code": "MEDIA_ASSET_PROCESSING_FAILED"}),
            ErrorClass.REJECTED,
            False,
            "media_processing_failed",
        ),
        (httpx.Response(404, json={"code": "NOT_FOUND"}), ErrorClass.VALIDATION, False, "not_found"),
        (httpx.Response(422), ErrorClass.VALIDATION, False, "platform_validation"),
        (httpx.Response(426), ErrorClass.REJECTED, False, "version_unsupported"),
    ],
)
async def test_post_creation_failures_are_classified_and_never_retried(
    reply: httpx.Response | Exception, error_class: ErrorClass, ambiguous: bool, code: str
) -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/rest/posts", reply)
    provider, _ = build(fake)
    handle = UploadHandle(state={"video": VIDEO_URN, "available": True}, completed=True)

    with pytest.raises(Exception) as raised:  # noqa: PT011
        await provider.publish(member_context(), handle, publish_request())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous, classified.code) == (error_class, ambiguous, code)
    assert len(fake.calls("POST", f"{API}/rest/posts")) == 1


async def test_a_daily_throttle_waits_until_midnight_utc() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/rest/posts", httpx.Response(429, json={"code": "TOO_MANY_REQUESTS"}))
    provider, _ = build(fake)
    handle = UploadHandle(state={"video": VIDEO_URN, "available": True}, completed=True)

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(member_context(), handle, publish_request())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert classified.error_class is ErrorClass.RATE_LIMITED
    assert classified.retry_after == timedelta(hours=12)
    assert not classified.ambiguous


async def test_member_posts_cannot_be_looked_up_so_the_outcome_stays_for_the_user() -> None:
    fake = FakeHttp()
    provider, _ = build(fake)
    query = StatusQuery(window_start=NOW, window_end=NOW + timedelta(minutes=5), caption="hello")

    result = await provider.fetch_status(member_context(), query)

    assert result.state is PostState.NOT_FOUND
    assert result.detail == "unresolvable"
    assert fake.requests == []


def finder_reply(*elements: dict[str, Any]) -> httpx.Response:
    return json_reply(200, {"elements": list(elements)})


def post_element(created: Any, **overrides: Any) -> dict[str, Any]:
    element: dict[str, Any] = {
        "id": "urn:li:share:700",
        "commentary": "Hello world",
        "createdAt": int(created.timestamp() * 1000),
        "lifecycleState": "PUBLISHED",
        "content": {"media": {"id": VIDEO_URN}},
    }
    element.update(overrides)
    return element


async def test_an_organization_post_is_found_in_the_recent_posts_by_its_video_and_window() -> None:
    fake = FakeHttp()
    fake.on(
        "GET",
        f"{API}/rest/posts?",
        finder_reply(
            post_element(NOW - timedelta(days=3), id="urn:li:share:old"),
            post_element(NOW + timedelta(minutes=1)),
            post_element(
                NOW + timedelta(minutes=1), id="urn:li:share:other", content={"media": {"id": "urn:li:video:X"}}
            ),
        ),
    )
    provider, _ = build(fake)
    query = StatusQuery(
        window_start=NOW,
        window_end=NOW + timedelta(minutes=5),
        caption="Hello world",
        handle=UploadHandle(state={"video": VIDEO_URN}),
    )

    result = await provider.fetch_status(organization_context(), query)

    assert result.state is PostState.PUBLISHED
    assert result.external_post_id == "urn:li:share:700"
    assert result.external_url == "https://www.linkedin.com/feed/update/urn:li:share:700/"
    call = fake.requests[0]
    assert call.headers["x-restli-method"] == "FINDER"
    assert call.query["q"] == "author"
    assert call.query["author"] == "urn:li:organization:9876"
    assert call.query["sortBy"] == "CREATED"


async def test_matching_falls_back_to_the_escaped_caption_and_reports_ambiguity() -> None:
    fake = FakeHttp()
    fake.on(
        "GET",
        f"{API}/rest/posts?",
        finder_reply(
            post_element(NOW, id="urn:li:share:1", commentary="Hi \\(there\\)", content=None),
            post_element(NOW, id="urn:li:share:2", commentary="Hi \\(there\\)", content=None),
        ),
    )
    provider, _ = build(fake)
    query = StatusQuery(window_start=NOW, window_end=NOW + timedelta(minutes=5), caption="Hi (there)")

    result = await provider.fetch_status(organization_context(), query)

    assert result.state is PostState.NOT_FOUND
    assert result.detail == "ambiguous_match"


async def test_no_match_in_the_window_keeps_the_target_unresolved() -> None:
    fake = FakeHttp()
    fake.on("GET", f"{API}/rest/posts?", finder_reply(post_element(NOW - timedelta(days=1))))
    provider, _ = build(fake)
    query = StatusQuery(window_start=NOW, window_end=NOW + timedelta(minutes=5), caption="Hello world")

    result = await provider.fetch_status(organization_context(), query)

    assert result.state is PostState.NOT_FOUND
    assert result.detail is None


async def test_a_known_organization_post_is_read_back_by_its_urn() -> None:
    fake = FakeHttp()
    fake.on(
        "GET",
        f"{API}/rest/posts/urn%3Ali%3Ashare%3A700",
        json_reply(200, {"lifecycleState": "PUBLISH_REQUESTED"}),
        json_reply(200, {"lifecycleState": "PUBLISHED"}),
        httpx.Response(404, json={"code": "NOT_FOUND"}),
    )
    provider, _ = build(fake)
    query = StatusQuery(window_start=NOW, window_end=NOW, external_post_id="urn:li:share:700")

    processing = await provider.fetch_status(organization_context(), query)
    published = await provider.fetch_status(organization_context(), query)
    missing = await provider.fetch_status(organization_context(), query)

    assert processing.state is PostState.PROCESSING
    assert published.state is PostState.PUBLISHED
    assert missing.state is PostState.NOT_FOUND
    assert fake.requests[0].query == {"viewContext": "AUTHOR"}


@pytest.mark.parametrize("character", list(RESERVED_CHARACTERS))
def test_every_reserved_character_is_escaped_with_a_backslash(character: str) -> None:
    assert escape_commentary(f"a{character}b") == f"a\\{character}b"


def test_the_reserved_set_matches_the_little_text_format() -> None:
    assert set(RESERVED_CHARACTERS) == set("|{}@[]()<>#\\*_~")
    assert escape_commentary("plain text, 100% fine.") == "plain text, 100% fine."
    assert escape_commentary("\\") == "\\\\"


def test_hashtags_are_reduced_to_words_and_appended_unescaped() -> None:
    assert compose_commentary("Hi", ("#motionile", "AI & ML", "", "!!!")) == "Hi\n\n#motionile #AIML"
    assert compose_commentary(None, ()) == ""


async def test_tokens_never_appear_in_classified_messages_or_checkpoints() -> None:
    fake = FakeHttp()
    script_happy_upload(fake)
    provider, _ = build(fake)
    sink = RecordingSink()
    request = publish_request()
    handle = await provider.prepare(member_context(), request)
    await provider.upload(member_context(), handle, request, sink)

    assert all(ACCESS_VALUE not in repr(saved.to_state()) for saved in sink.saved)

    leaking = FakeHttp()
    leaking.on(
        "POST",
        f"{API}/rest/posts",
        httpx.Response(401, json={"code": "EMPTY_ACCESS_TOKEN", "message": f"token {ACCESS_VALUE} was rejected"}),
    )
    second, _ = build(leaking)
    with pytest.raises(ProviderCallError) as raised:
        await second.publish(
            member_context(), UploadHandle(state={"video": VIDEO_URN, "available": True}, completed=True), request
        )
    classified = second.classify_error(raised.value, Stage.PUBLISH)
    assert ACCESS_VALUE not in classified.message


async def test_requests_outside_the_allowlist_are_blocked_by_the_http_client() -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    with pytest.raises(OutboundRequestBlockedError):
        await provider.http.request("GET", "https://evil.example.com/rest/posts")

    assert fake.requests == []
