import ipaddress

import httpx
import pytest
from tests.unit.modules.integrations.support import BASIC_METHOD, PUBLIC_METHOD, Harness, build_harness

from motionile.core.config import OutboundHttpSettings
from motionile.core.http.safe_client import IPAddress, Resolver, SafeHttpClient
from motionile.core.security.tokens import token_hash
from motionile.modules.integrations.client_metadata import SafeDocumentFetcher, describe_registration
from motionile.modules.integrations.exceptions import ClientDocumentError, OAuthProtocolError


@pytest.fixture
def harness() -> Harness:
    return build_harness()


async def test_dynamic_registration_of_a_public_client(harness: Harness) -> None:
    registered = await harness.server.register(
        {
            "client_name": "Claude",
            "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "application_type": "web",
        },
        "203.0.113.9",
    )
    assert registered.client_secret is None
    assert registered.token_endpoint_auth_method == PUBLIC_METHOD
    assert registered.grant_types == ["authorization_code", "refresh_token"]
    assert registered.response_types == ["code"]
    assert registered.application_type == "web"
    (client,) = harness.world.clients.values()
    assert client.client_id == registered.client_id
    assert client.registration_type == "dynamic"
    assert client.registration_ip == "203.0.113.9"
    assert client.is_verified is False


async def test_dynamic_registration_of_a_confidential_client_returns_the_secret_once(harness: Harness) -> None:
    registered = await harness.server.register({"redirect_uris": ["http://localhost/callback"]}, None)
    assert registered.token_endpoint_auth_method == BASIC_METHOD
    assert registered.client_secret is not None
    assert registered.client_secret_expires_at == 0
    (client,) = harness.world.clients.values()
    assert client.client_secret_hash == token_hash(registered.client_secret)
    assert client.name == "localhost"


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        ([], "invalid_client_metadata"),
        ({}, "invalid_redirect_uri"),
        ({"redirect_uris": "https://a.example/cb"}, "invalid_client_metadata"),
        ({"redirect_uris": ["http://a.example/cb"]}, "invalid_redirect_uri"),
        ({"redirect_uris": ["https://a.example/cb#x"]}, "invalid_redirect_uri"),
        ({"redirect_uris": ["custom://cb"]}, "invalid_redirect_uri"),
        (
            {"redirect_uris": ["https://a.example/cb"], "token_endpoint_auth_method": "private_key_jwt"},
            "invalid_client_metadata",
        ),
        ({"redirect_uris": ["https://a.example/cb"], "grant_types": ["implicit"]}, "invalid_client_metadata"),
        ({"redirect_uris": ["https://a.example/cb"], "response_types": ["token"]}, "invalid_client_metadata"),
        ({"redirect_uris": ["https://a.example/cb"], "client_name": "x" * 201}, "invalid_client_metadata"),
        ({"redirect_uris": ["https://a.example/cb"], "client_uri": "http://a.example"}, "invalid_client_metadata"),
        ({"redirect_uris": ["https://a.example/cb"], "application_type": "desktop"}, "invalid_client_metadata"),
    ],
)
async def test_registration_rejects_invalid_metadata(harness: Harness, payload: object, error: str) -> None:
    with pytest.raises(OAuthProtocolError) as raised:
        await harness.server.register(payload, None)
    assert raised.value.error == error
    assert not harness.world.clients


def test_registration_ignores_unknown_fields_and_normalises_grants() -> None:
    description = describe_registration(
        {
            "redirect_uris": ["https://a.example/cb"],
            "contacts": ["a@example.com"],
            "grant_types": ["authorization_code"],
        }
    )
    assert description.grant_types == ("authorization_code", "refresh_token")


def private_resolver(address: str) -> Resolver:
    async def resolve(host: str, port: int) -> list[IPAddress]:
        del host, port
        return [ipaddress.ip_address(address)]

    return resolve


@pytest.mark.parametrize("address", ["10.0.0.5", "127.0.0.1", "169.254.169.254", "::1", "fd00::1"])
async def test_document_fetches_refuse_private_addresses(address: str) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unexpected request to {request.url}")

    client = SafeHttpClient(
        OutboundHttpSettings(), resolver=private_resolver(address), transport=httpx.MockTransport(refuse)
    )
    fetcher = SafeDocumentFetcher(client)
    with pytest.raises(ClientDocumentError):
        await fetcher.fetch("https://client.example/oauth/client.json")
    await client.aclose()


async def test_document_fetches_refuse_http_and_oversized_or_failed_documents() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/large.json":
            return httpx.Response(200, content=b"{" + b" " * (70 * 1024) + b"}")
        if request.url.path == "/missing.json":
            return httpx.Response(404)
        return httpx.Response(200, json={"ok": True}, headers={"Cache-Control": "max-age=600"})

    client = SafeHttpClient(
        OutboundHttpSettings(), resolver=private_resolver("93.184.215.14"), transport=httpx.MockTransport(respond)
    )
    fetcher = SafeDocumentFetcher(client)
    with pytest.raises(ClientDocumentError):
        await fetcher.fetch("http://client.example/client.json")
    with pytest.raises(ClientDocumentError):
        await fetcher.fetch("https://client.example/large.json")
    with pytest.raises(ClientDocumentError):
        await fetcher.fetch("https://client.example/missing.json")
    fetched = await fetcher.fetch("https://client.example/client.json")
    assert fetched.cache_control == "max-age=600"
    await client.aclose()
