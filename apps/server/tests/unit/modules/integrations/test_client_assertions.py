from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import jwt
import orjson
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
from jwt.algorithms import ECAlgorithm, OKPAlgorithm, RSAAlgorithm
from tests.unit.modules.integrations.support import (
    ISSUER,
    REDIRECT,
    RESOURCE,
    VERIFIER,
    Harness,
    build_harness,
)

from motionile.core.ids import new_id
from motionile.modules.integrations.client_assertions import JWKS_REFRESH_NAMESPACE, ClientKeys, signing_key
from motionile.modules.integrations.client_metadata import PRIVATE_KEY_JWT, FetchedDocument, describe_document
from motionile.modules.integrations.exceptions import (
    ClientDocumentError,
    InvalidClientError,
    OAuthProtocolError,
)
from motionile.modules.integrations.http import assertion_credentials
from motionile.modules.integrations.models import McpClient
from motionile.modules.integrations.oauth_server import ClientCredentials

CLIENT_ID = "https://agent.example/oauth/client.json"
JWKS_URI = "https://agent.example/oauth/jwks.json"
TOKEN_ENDPOINT = f"{ISSUER}/v1/oauth/token"
EC_KEY = ec.generate_private_key(ec.SECP256R1())
RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ED_KEY = ed25519.Ed25519PrivateKey.generate()
OTHER_EC_KEY = ec.generate_private_key(ec.SECP256R1())


def public_jwk(algorithm: str, kid: str) -> dict[str, Any]:
    if algorithm == "ES256":
        jwk = ECAlgorithm.to_jwk(EC_KEY.public_key(), as_dict=True)
    elif algorithm == "RS256":
        jwk = RSAAlgorithm.to_jwk(RSA_KEY.public_key(), as_dict=True)
    else:
        jwk = OKPAlgorithm.to_jwk(ED_KEY.public_key(), as_dict=True)
    return {**jwk, "kid": kid, "use": "sig", "alg": algorithm}


PRIVATE: Mapping[str, Any] = {"ES256": EC_KEY, "RS256": RSA_KEY, "EdDSA": ED_KEY}


@pytest.fixture
def harness() -> Harness:
    built = build_harness()
    built.add_user()
    built.jwks.documents[JWKS_URI] = jwks(
        public_jwk("ES256", "ec"), public_jwk("RS256", "rsa"), public_jwk("EdDSA", "ed")
    )
    return built


def jwks(*keys: dict[str, Any], cache_control: str = "max-age=600") -> FetchedDocument:
    return FetchedDocument(body=orjson.dumps({"keys": list(keys)}), cache_control=cache_control)


def key_client(harness: Harness) -> McpClient:
    client = harness.add_client(client_id=CLIENT_ID, registration_type="metadata_document", method=PRIVATE_KEY_JWT)
    client.jwks_uri = JWKS_URI
    client.metadata_fetched_at = harness.clock.now()
    client.metadata_expires_at = harness.clock.now() + timedelta(hours=1)
    return client


def claims(harness: Harness, **overrides: object) -> dict[str, object]:
    now = int(harness.clock.now().timestamp())
    values: dict[str, object] = {
        "iss": CLIENT_ID,
        "sub": CLIENT_ID,
        "aud": ISSUER,
        "iat": now,
        "exp": now + 60,
        "jti": str(new_id()),
    }
    values.update(overrides)
    return {name: value for name, value in values.items() if value is not None}


def assertion(
    harness: Harness, algorithm: str = "ES256", kid: str | None = "ec", key: Any = None, **overrides: object
) -> str:
    headers = {"kid": kid} if kid is not None else {}
    return jwt.encode(claims(harness, **overrides), key or PRIVATE[algorithm], algorithm=algorithm, headers=headers)


def signed(values: dict[str, object]) -> str:
    return jwt.encode(values, PRIVATE["ES256"], algorithm="ES256", headers={"kid": "ec"})


def lock_key(harness: Harness) -> str:
    return ClientKeys(harness.jwks, harness.redis).key(JWKS_REFRESH_NAMESPACE, JWKS_URI)


async def refresh_window_passed(harness: Harness) -> None:
    await harness.redis.delete(lock_key(harness))


def credentials(token: str, client_id: str | None = CLIENT_ID) -> ClientCredentials:
    return ClientCredentials(client_id=client_id, client_secret=None, method="jwt", assertion=token)


async def exchange(harness: Harness, client: McpClient, token: str) -> str:
    code = await harness.code(client)
    issued = await harness.server.token(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": VERIFIER,
            "resource": RESOURCE,
        },
        credentials(token),
    )
    return issued.access_token


@pytest.mark.parametrize(("algorithm", "kid"), [("ES256", "ec"), ("RS256", "rsa"), ("EdDSA", "ed")])
async def test_a_private_key_jwt_client_authenticates_with_each_asymmetric_algorithm(
    harness: Harness, algorithm: str, kid: str
) -> None:
    client = key_client(harness)

    token = await exchange(harness, client, assertion(harness, algorithm, kid))

    assert (await harness.service.authenticate_bearer(token)).client_id == CLIENT_ID
    assert harness.jwks.calls == [JWKS_URI]


async def test_the_key_set_is_cached(harness: Harness) -> None:
    client = key_client(harness)
    await harness.server.authenticate_client(credentials(assertion(harness)))
    await harness.server.authenticate_client(credentials(assertion(harness)))

    assert harness.jwks.calls == [JWKS_URI]
    assert client.token_endpoint_auth_method == PRIVATE_KEY_JWT


async def test_an_unknown_kid_refreshes_the_key_set_once(harness: Harness) -> None:
    key_client(harness)
    await harness.server.authenticate_client(credentials(assertion(harness)))
    harness.jwks.documents[JWKS_URI] = jwks(public_jwk("ES256", "rotated"))
    await refresh_window_passed(harness)

    await harness.server.authenticate_client(credentials(assertion(harness, kid="rotated")))
    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(credentials(assertion(harness, kid="missing")))

    assert harness.jwks.calls == [JWKS_URI, JWKS_URI]


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": f"{ISSUER}/v1/oauth/revoke"},
        {"aud": TOKEN_ENDPOINT},
        {"aud": [ISSUER]},
        {"aud": [TOKEN_ENDPOINT, "https://other.example"]},
        {"aud": [ISSUER, "https://other.example"]},
        {"iss": "https://evil.example/client.json"},
        {"sub": "https://evil.example/client.json"},
        {"iat": -120, "exp": -60},
        {"iat": 600, "exp": 660},
        {"exp": int(timedelta(hours=1).total_seconds())},
        {"jti": None},
    ],
)
async def test_assertions_with_bad_claims_are_refused(harness: Harness, overrides: dict[str, object]) -> None:
    key_client(harness)
    now = int(harness.clock.now().timestamp())
    shifted = {
        name: now + value if name in {"iat", "exp"} and isinstance(value, int) else value
        for name, value in overrides.items()
    }

    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(credentials(signed(claims(harness, **shifted))))


async def test_a_forged_assertion_signed_by_another_key_is_refused(harness: Harness) -> None:
    key_client(harness)

    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(credentials(assertion(harness, key=OTHER_EC_KEY)))


@pytest.mark.parametrize("algorithm", ["HS256", "none"])
async def test_symmetric_and_unsigned_assertions_are_refused(harness: Harness, algorithm: str) -> None:
    key_client(harness)
    token = jwt.encode(
        claims(harness),
        "" if algorithm == "none" else "a-shared-secret-that-is-long-enough-for-hmac",
        algorithm=algorithm,
    )

    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(credentials(token))


async def test_a_replayed_assertion_is_refused(harness: Harness) -> None:
    key_client(harness)
    token = assertion(harness)
    await harness.server.authenticate_client(credentials(token))

    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(credentials(token))


async def test_a_key_client_cannot_fall_back_to_public_authentication(harness: Harness) -> None:
    client = key_client(harness)

    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(harness.credentials(client))


async def test_a_public_client_cannot_send_an_assertion(harness: Harness) -> None:
    client = harness.add_client()

    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(credentials(assertion(harness), client_id=client.client_id))


async def test_a_key_set_that_cannot_be_fetched_refuses_the_client(harness: Harness) -> None:
    key_client(harness)
    del harness.jwks.documents[JWKS_URI]

    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(credentials(assertion(harness)))


async def test_a_failing_key_set_is_fetched_once_and_then_refused_from_the_cache(harness: Harness) -> None:
    key_client(harness)
    del harness.jwks.documents[JWKS_URI]

    for _ in range(2):
        with pytest.raises(InvalidClientError):
            await harness.server.authenticate_client(credentials(assertion(harness)))
    await refresh_window_passed(harness)
    harness.jwks.documents[JWKS_URI] = jwks(public_jwk("ES256", "ec"))
    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(credentials(assertion(harness)))

    assert harness.jwks.calls == [JWKS_URI]


async def test_an_unparsable_key_set_is_cached_as_unavailable(harness: Harness) -> None:
    key_client(harness)
    harness.jwks.documents[JWKS_URI] = FetchedDocument(body=b"<html>", cache_control=None)

    for _ in range(2):
        with pytest.raises(InvalidClientError):
            await harness.server.authenticate_client(credentials(assertion(harness)))

    assert harness.jwks.calls == [JWKS_URI]


async def test_a_cold_fetch_holds_the_per_uri_lock(harness: Harness) -> None:
    key_client(harness)
    await harness.redis.set(lock_key(harness), "1", ttl=timedelta(minutes=1))

    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(credentials(assertion(harness)))

    assert harness.jwks.calls == []


@pytest.mark.parametrize(
    "overrides",
    [{"aud": TOKEN_ENDPOINT}, {"iss": "https://evil.example/client.json"}, {"iat": -600, "exp": -540}],
)
async def test_an_obviously_bad_assertion_is_refused_before_any_key_set_fetch(
    harness: Harness, overrides: dict[str, object]
) -> None:
    key_client(harness)
    now = int(harness.clock.now().timestamp())
    shifted = {
        name: now + value if name in {"iat", "exp"} and isinstance(value, int) else value
        for name, value in overrides.items()
    }

    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(credentials(signed(claims(harness, **shifted))))

    assert harness.jwks.calls == []


async def test_the_issuer_identifier_is_the_accepted_audience(harness: Harness) -> None:
    key_client(harness)

    await harness.server.authenticate_client(credentials(signed(claims(harness, aud=ISSUER))))


@pytest.mark.parametrize(("typ", "accepted"), [("client-authentication+jwt", True), ("JWT", True), ("at+jwt", False)])
async def test_only_client_authentication_types_are_accepted(harness: Harness, typ: str, accepted: bool) -> None:
    key_client(harness)
    token = jwt.encode(claims(harness), PRIVATE["ES256"], algorithm="ES256", headers={"kid": "ec", "typ": typ})

    if accepted:
        await harness.server.authenticate_client(credentials(token))
    else:
        with pytest.raises(InvalidClientError):
            await harness.server.authenticate_client(credentials(token))


async def test_published_private_keys_are_ignored(harness: Harness) -> None:
    key_client(harness)
    harness.jwks.documents[JWKS_URI] = jwks({**ECAlgorithm.to_jwk(EC_KEY, as_dict=True), "kid": "ec"})

    with pytest.raises(InvalidClientError):
        await harness.server.authenticate_client(credentials(assertion(harness)))


def test_weak_rsa_keys_and_mismatched_curves_are_never_selected() -> None:
    weak = rsa.generate_private_key(public_exponent=65537, key_size=1024)  # noqa: S505
    weak_jwk = {**RSAAlgorithm.to_jwk(weak.public_key(), as_dict=True), "kid": "weak"}
    p384 = {**ECAlgorithm.to_jwk(ec.generate_private_key(ec.SECP384R1()).public_key(), as_dict=True), "kid": "p384"}

    assert signing_key([weak_jwk], "RS256", "weak") is None
    assert signing_key([p384], "ES256", "p384") is None
    assert signing_key([public_jwk("ES256", "ec"), public_jwk("ES256", "ec2")], "ES256", None) is None
    assert signing_key([public_jwk("ES256", "ec")], "ES256", None) is not None


async def test_the_revocation_endpoint_authenticates_key_clients_too(harness: Harness) -> None:
    client = key_client(harness)
    code = await harness.code(client)
    issued = await harness.server.token(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": VERIFIER,
            "resource": RESOURCE,
        },
        credentials(assertion(harness)),
    )

    await harness.server.revoke({"token": issued.refresh_token}, credentials(assertion(harness)))

    (grant,) = harness.world.grants.values()
    assert grant.revoke_reason == "client"


def document_body(**fields: object) -> bytes:
    return orjson.dumps({"client_id": CLIENT_ID, "client_name": "Agent", "redirect_uris": [REDIRECT], **fields})


def test_a_document_with_private_key_jwt_and_a_jwks_uri_becomes_a_key_client() -> None:
    description = describe_document(
        CLIENT_ID, document_body(token_endpoint_auth_method=PRIVATE_KEY_JWT, jwks_uri=JWKS_URI)
    )

    assert description.token_endpoint_auth_method == PRIVATE_KEY_JWT
    assert description.jwks_uri == JWKS_URI


@pytest.mark.parametrize("jwks_uri", [None, "http://agent.example/jwks.json"])
def test_a_private_key_jwt_document_needs_an_https_jwks_uri(jwks_uri: str | None) -> None:
    fields: dict[str, object] = {"token_endpoint_auth_method": PRIVATE_KEY_JWT}
    if jwks_uri is not None:
        fields["jwks_uri"] = jwks_uri

    with pytest.raises(ClientDocumentError):
        describe_document(CLIENT_ID, document_body(**fields))


async def test_the_token_route_parses_assertions_and_keeps_oauth_errors(harness: Harness) -> None:
    token = assertion(harness)
    parsed = assertion_credentials(
        {"client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer", "client_assertion": token}
    )
    assert parsed.client_id == CLIENT_ID
    assert parsed.method == "jwt"
    with pytest.raises(OAuthProtocolError) as refused:
        assertion_credentials({"client_assertion_type": "urn:example:other", "client_assertion": token})
    assert refused.value.error == "invalid_request"
