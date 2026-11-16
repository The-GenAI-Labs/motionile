import base64
from collections.abc import AsyncIterator

import httpx
import jwt
import pytest
from fastapi import APIRouter
from tests.fakes.resources import make_resources
from tests.fakes.settings import make_settings
from tests.unit.modules.integrations.support import (
    BASIC_METHOD,
    CONSENT,
    ISSUER,
    PUBLIC_METHOD,
    RESOURCE,
    VERIFIER,
    Harness,
    build_harness,
    query_of,
)

from motionile.entrypoints.http_app import HttpAppSpec, build_http_app
from motionile.modules.integrations.dependencies import get_authorization_server
from motionile.modules.integrations.oauth_router import oauth_discovery_router, oauth_router
from motionile.modules.integrations.oauth_server import AuthorizationServer
from motionile.modules.integrations.pkce import s256_challenge

PARTNER_CREDENTIAL = "p@ss word"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


@pytest.fixture
def harness() -> Harness:
    built = build_harness()
    built.add_user()
    return built


@pytest.fixture
async def http(harness: Harness) -> AsyncIterator[httpx.AsyncClient]:
    resources = make_resources(make_settings())
    v1 = APIRouter(prefix="/v1")
    v1.include_router(oauth_router)
    app = build_http_app(
        HttpAppSpec(title="test", routers=(v1, oauth_discovery_router)),
        settings=resources.settings,
        resources=resources,
    )

    def server() -> AuthorizationServer:
        return harness.server

    app.dependency_overrides[get_authorization_server] = server
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://api.test") as client:
        yield client
    await resources.aclose()


async def test_discovery_document_is_served_at_the_origin_root(http: httpx.AsyncClient) -> None:
    response = await http.get("/.well-known/oauth-authorization-server")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=300"
    body = response.json()
    assert body["issuer"] == ISSUER
    assert body["token_endpoint"] == f"{ISSUER}/v1/oauth/token"
    assert body["client_id_metadata_document_supported"] is True
    assert body["code_challenge_methods_supported"] == ["S256"]


async def test_authorize_redirects_to_consent_and_rejects_repeated_parameters(
    http: httpx.AsyncClient, harness: Harness
) -> None:
    client = harness.add_client()
    params = {
        "client_id": client.client_id,
        "redirect_uri": client.redirect_uris[0],
        "response_type": "code",
        "code_challenge": s256_challenge(VERIFIER),
        "code_challenge_method": "S256",
        "resource": RESOURCE,
        "state": "abc",
    }
    response = await http.get("/v1/oauth/authorize", params=params)
    assert response.status_code == 302
    assert response.headers["location"].startswith(f"{CONSENT}?request=")
    assert response.headers["cache-control"] == "no-store"
    repeated = await http.get(
        "/v1/oauth/authorize", params=[*params.items(), ("scope", "videos:read"), ("scope", "videos:create")]
    )
    assert query_of(repeated.headers["location"])["error"] == "invalid_request"


async def test_token_endpoint_speaks_oauth_errors(http: httpx.AsyncClient, harness: Harness) -> None:
    json_body = await http.post("/v1/oauth/token", json={"grant_type": "authorization_code"})
    assert json_body.status_code == 400
    assert json_body.json()["error"] == "invalid_request"
    assert json_body.headers["cache-control"] == "no-store"
    assert json_body.headers["content-type"].startswith("application/json")
    repeated = await http.post("/v1/oauth/token", content="grant_type=a&grant_type=b", headers=FORM)
    assert repeated.json() == {"error": "invalid_request", "error_description": "grant_type must not be repeated"}
    unknown = await http.post("/v1/oauth/token", data={"grant_type": "authorization_code", "client_id": "nobody"})
    assert unknown.status_code == 401
    assert unknown.json()["error"] == "invalid_client"
    assert unknown.headers["www-authenticate"].startswith("Basic")
    malformed = await http.post(
        "/v1/oauth/token", data={"grant_type": "authorization_code"}, headers={"Authorization": "Basic !!!"}
    )
    assert malformed.status_code == 401
    harness.add_client()
    too_big = await http.post("/v1/oauth/token", content="a=" + "b" * 20000, headers=FORM)
    assert too_big.status_code == 400


async def test_a_forged_client_assertion_gets_an_oauth_invalid_client(
    http: httpx.AsyncClient, harness: Harness
) -> None:
    client = harness.add_client(
        client_id="https://agent.example/client.json", registration_type="metadata_document", method="private_key_jwt"
    )
    client.jwks_uri = "https://agent.example/jwks.json"
    forged = jwt.encode({"iss": client.client_id, "sub": client.client_id}, "forged-shared-secret-of-enough-length")
    response = await http.post(
        "/v1/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": "anything",
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            "client_assertion": forged,
        },
    )
    assert response.status_code == 401
    assert response.json()["error"] == "invalid_client"
    assert response.headers["cache-control"] == "no-store"
    mixed = await http.post(
        "/v1/oauth/token",
        data={"grant_type": "refresh_token", "client_assertion": forged, "client_secret": "x"},
    )
    assert mixed.status_code == 400
    assert mixed.json()["error"] == "invalid_request"


async def test_confidential_client_exchanges_a_code_with_basic_authentication(
    http: httpx.AsyncClient, harness: Harness
) -> None:
    client = harness.add_client(client_id="partner:1", method=BASIC_METHOD, secret=PARTNER_CREDENTIAL)
    code = await harness.code(client)
    credentials = base64.b64encode(b"partner%3A1:p%40ss+word").decode()
    response = await http.post(
        "/v1/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": client.redirect_uris[0],
            "code_verifier": VERIFIER,
            "resource": RESOURCE,
        },
        headers={"Authorization": f"Basic {credentials}"},
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"access_token", "token_type", "expires_in", "refresh_token", "scope"}
    revoked = await http.post(
        "/v1/oauth/revoke",
        data={"token": body["refresh_token"], "token_type_hint": "refresh_token"},
        headers={"Authorization": f"Basic {credentials}"},
    )
    assert revoked.status_code == 200
    assert revoked.json() == {}


async def test_registration_endpoint(http: httpx.AsyncClient) -> None:
    not_json = await http.post("/v1/oauth/register", content="x=1", headers=FORM)
    assert not_json.status_code == 400
    assert not_json.json()["error"] == "invalid_client_metadata"
    invalid = await http.post("/v1/oauth/register", json={"redirect_uris": ["http://evil.example/cb"]})
    assert invalid.json()["error"] == "invalid_redirect_uri"
    created = await http.post(
        "/v1/oauth/register",
        json={"redirect_uris": ["https://claude.ai/api/mcp/auth_callback"], "token_endpoint_auth_method": "none"},
    )
    assert created.status_code == 201
    assert created.headers["cache-control"] == "no-store"
    body = created.json()
    assert "client_secret" not in body
    assert body["token_endpoint_auth_method"] == PUBLIC_METHOD
