import base64

import httpx
from pydantic import SecretStr
from tests.fakes.social_http import ACCESS_VALUE, CLIENT_VALUE, REFRESH_VALUE, FakeHttp, json_reply

from motionile.modules.publishing import Platform
from motionile.modules.publishing.providers import ClientCredentials, ProviderConfig
from motionile.modules.publishing.providers.redaction import RedactingHttp, client_secrets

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


async def test_a_malformed_basic_credential_is_ignored() -> None:
    fake = FakeHttp()
    fake.on("GET", URL, httpx.Response(200, content=b"plain"))

    response = await wrapped(fake).request("GET", URL, headers={"Authorization": "Basic not-base64!!"})

    assert response.content == b"plain"


def test_client_secrets_come_from_the_provider_config() -> None:
    with_client = ProviderConfig(platform=Platform.X, client=ClientCredentials("id", SecretStr(CLIENT_VALUE)))

    assert client_secrets(with_client) == [CLIENT_VALUE]
    assert client_secrets(ProviderConfig(platform=Platform.X)) == []
