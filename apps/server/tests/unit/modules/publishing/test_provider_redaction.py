import base64

import httpx
import pytest
from pydantic import SecretStr
from tests.fakes.social_http import ACCESS_VALUE, CLIENT_VALUE, REFRESH_VALUE, FakeHttp, json_reply

from motionile.core.http.safe_client import HostPinViolationError
from motionile.modules.publishing import Platform
from motionile.modules.publishing.providers import ClientCredentials, ProviderConfig, PublisherProvider
from motionile.modules.publishing.providers.blogger import BloggerProvider
from motionile.modules.publishing.providers.devto import DevtoProvider
from motionile.modules.publishing.providers.facebook import FacebookProvider
from motionile.modules.publishing.providers.ghost import GhostProvider
from motionile.modules.publishing.providers.hashnode import HashnodeProvider
from motionile.modules.publishing.providers.instagram import InstagramProvider
from motionile.modules.publishing.providers.redaction import RedactingHttp, client_secrets
from motionile.modules.publishing.providers.threads import ThreadsProvider
from motionile.modules.publishing.providers.wordpress import WordpressProvider
from motionile.modules.publishing.providers.youtube import YouTubeProvider

URL = "https://api.example.test/echo"


def wrapped(fake: FakeHttp, *secrets: str) -> RedactingHttp:
    return RedactingHttp(fake.client(("api.example.test",)), secrets)


async def test_a_bearer_token_echoed_by_the_platform_is_removed_from_the_answer() -> None:
    fake = FakeHttp()
    fake.on("GET", URL, json_reply(401, {"message": f"token {ACCESS_VALUE} expired"}))

    response = await wrapped(fake).request("GET", URL, headers={"Authorization": f"Bearer {ACCESS_VALUE}"})

    assert ACCESS_VALUE.encode() not in response.content
    assert b"[redacted]" in response.content
    assert response.status_code == 401


async def test_the_secret_inside_a_basic_credential_is_learned() -> None:
    fake = FakeHttp()
    fake.on("POST", URL, json_reply(400, {"detail": f"bad secret {CLIENT_VALUE} and basic"}))
    credential = base64.b64encode(f"client-id-1:{CLIENT_VALUE}".encode()).decode()

    response = await wrapped(fake).post_form(
        URL, {"grant_type": "refresh_token"}, headers={"Authorization": f"Basic {credential}"}
    )

    assert CLIENT_VALUE.encode() not in response.content


async def test_sensitive_form_values_are_learned_but_ordinary_ones_are_not() -> None:
    fake = FakeHttp()
    fake.on("POST", URL, json_reply(400, {"detail": f"{REFRESH_VALUE} was sent for redirect-value-123"}))

    response = await wrapped(fake).post_form(
        URL, {"refresh_token": REFRESH_VALUE, "redirect_uri": "redirect-value-123"}
    )

    assert REFRESH_VALUE.encode() not in response.content
    assert b"redirect-value-123" in response.content


async def test_secrets_known_up_front_are_removed_and_short_values_are_ignored() -> None:
    fake = FakeHttp()
    fake.on("GET", URL, json_reply(200, {"a": CLIENT_VALUE, "b": "short"}))

    response = await wrapped(fake, CLIENT_VALUE, "short").request("GET", URL)

    assert CLIENT_VALUE.encode() not in response.content
    assert b"short" in response.content


async def test_an_answer_without_secrets_is_returned_untouched() -> None:
    fake = FakeHttp()
    fake.on("GET", URL, httpx.Response(200, content=b"plain"))

    response = await wrapped(fake).request("GET", URL, headers={"Authorization": f"Bearer {ACCESS_VALUE}"})

    assert response.content == b"plain"


async def test_a_raw_authorization_value_without_a_scheme_is_learned() -> None:
    fake = FakeHttp()
    fake.on("GET", URL, json_reply(401, {"message": f"unknown token {ACCESS_VALUE}"}))

    response = await wrapped(fake).request("GET", URL, headers={"Authorization": ACCESS_VALUE})

    assert ACCESS_VALUE.encode() not in response.content
    assert b"[redacted]" in response.content


async def test_api_key_headers_are_learned() -> None:
    fake = FakeHttp()
    fake.on("GET", URL, json_reply(401, {"error": f"key {ACCESS_VALUE} and {CLIENT_VALUE}"}))

    response = await wrapped(fake).request("GET", URL, headers={"api-key": ACCESS_VALUE, "X-Api-Key": CLIENT_VALUE})

    assert ACCESS_VALUE.encode() not in response.content
    assert CLIENT_VALUE.encode() not in response.content


async def test_a_pinned_view_keeps_the_known_secrets_and_the_pin() -> None:
    fake = FakeHttp()
    fake.on("GET", URL, json_reply(200, {"echo": CLIENT_VALUE}))

    response = await wrapped(fake, CLIENT_VALUE).pinned("api.example.test").request("GET", URL)

    assert CLIENT_VALUE.encode() not in response.content
    with pytest.raises(HostPinViolationError):
        await wrapped(fake, CLIENT_VALUE).pinned("other.example.test").request("GET", URL)


@pytest.mark.parametrize(
    "provider_class",
    [
        YouTubeProvider,
        BloggerProvider,
        FacebookProvider,
        InstagramProvider,
        ThreadsProvider,
        DevtoProvider,
        HashnodeProvider,
        WordpressProvider,
        GhostProvider,
    ],
)
def test_every_provider_talks_through_the_redacting_client(provider_class: type[PublisherProvider]) -> None:
    fake = FakeHttp()
    config = ProviderConfig(
        platform=provider_class.descriptor.platform, client=ClientCredentials("client-id", SecretStr(CLIENT_VALUE))
    )

    provider = provider_class(config, fake.client(("api.example.test",)))

    assert isinstance(provider.http, RedactingHttp)


async def test_a_malformed_basic_credential_is_ignored() -> None:
    fake = FakeHttp()
    fake.on("GET", URL, httpx.Response(200, content=b"plain"))

    response = await wrapped(fake).request("GET", URL, headers={"Authorization": "Basic not-base64!!"})

    assert response.content == b"plain"


def test_client_secrets_come_from_the_provider_config() -> None:
    with_client = ProviderConfig(platform=Platform.X, client=ClientCredentials("id", SecretStr(CLIENT_VALUE)))

    assert client_secrets(with_client) == [CLIENT_VALUE]
    assert client_secrets(ProviderConfig(platform=Platform.X)) == []
