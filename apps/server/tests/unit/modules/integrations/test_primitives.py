from datetime import timedelta

import pytest

from motionile.core.config import canonical_resource_url
from motionile.modules.integrations.api_keys import API_KEY_PATTERN, api_key_digest, generate_api_key, is_api_key
from motionile.modules.integrations.client_metadata import cache_lifetime, is_document_client_id
from motionile.modules.integrations.models import INTEGRATION_SCOPES
from motionile.modules.integrations.pkce import s256_challenge, valid_challenge, verifier_matches
from motionile.modules.integrations.redirects import (
    InvalidRedirectUriError,
    only_loopback,
    redirect_matches,
    validate_redirect_uri,
    validate_redirect_uris,
)
from motionile.modules.integrations.scopes import (
    DEFAULT_SCOPES,
    UnknownScopeError,
    parse_scope_parameter,
    scope_string,
)


def test_s256_matches_the_rfc_7636_example() -> None:
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert s256_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    assert verifier_matches(verifier, "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")


@pytest.mark.parametrize("verifier", [None, "short", "x" * 129, "a" * 42 + " ", "é" * 50])
def test_pkce_rejects_missing_or_malformed_verifiers(verifier: str | None) -> None:
    assert not verifier_matches(verifier, s256_challenge("v" * 64))


def test_pkce_rejects_a_plain_challenge() -> None:
    verifier = "v" * 64
    assert not verifier_matches(verifier, verifier[:43])
    assert not valid_challenge(verifier)
    assert valid_challenge(s256_challenge(verifier))


@pytest.mark.parametrize(
    "uri",
    [
        "https://claude.ai/api/mcp/auth_callback",
        "http://localhost/callback",
        "http://127.0.0.1:8123/callback",
        "http://[::1]/cb",
    ],
)
def test_allowed_redirect_uris(uri: str) -> None:
    assert validate_redirect_uri(uri) == uri


@pytest.mark.parametrize(
    "uri",
    [
        "http://example.com/callback",
        "https://example.com/cb#fragment",
        "https://user:pw@example.com/cb",
        "myapp://callback",
        "https:///nohost",
        "https://example.com/a b",
        "",
        "https://example.com/" + "a" * 2048,
        "https://example.com:0/cb",
    ],
)
def test_rejected_redirect_uris(uri: str) -> None:
    with pytest.raises(InvalidRedirectUriError):
        validate_redirect_uri(uri)


def test_redirect_uri_lists_are_bounded_and_unique() -> None:
    with pytest.raises(InvalidRedirectUriError):
        validate_redirect_uris([])
    with pytest.raises(InvalidRedirectUriError):
        validate_redirect_uris(["https://a.example/cb", "https://a.example/cb"])
    with pytest.raises(InvalidRedirectUriError):
        validate_redirect_uris([f"https://a.example/{index}" for index in range(21)])


def test_redirect_matching_is_exact_except_for_loopback_ports() -> None:
    registered = ["https://claude.ai/api/mcp/auth_callback", "http://localhost/callback", "http://127.0.0.1/callback"]
    assert redirect_matches(registered, "https://claude.ai/api/mcp/auth_callback")
    assert redirect_matches(registered, "http://localhost:53682/callback")
    assert redirect_matches(registered, "http://127.0.0.1:9/callback")
    assert not redirect_matches(registered, "https://claude.ai/api/mcp/auth_callback/")
    assert not redirect_matches(registered, "https://claude.ai/api/mcp/auth_callback?x=1")
    assert not redirect_matches(registered, "https://CLAUDE.ai/api/mcp/auth_callback")
    assert not redirect_matches(registered, "http://localhost:53682/other")
    assert not redirect_matches(registered, "http://[::1]:53682/callback")
    assert not redirect_matches(registered, "https://localhost:53682/callback")
    assert not redirect_matches(["https://a.example:8443/cb"], "https://a.example:9443/cb")


def test_only_loopback_detection() -> None:
    assert only_loopback(["http://localhost/cb", "http://127.0.0.1:1/cb"])
    assert not only_loopback(["http://localhost/cb", "https://a.example/cb"])


def test_scope_parsing() -> None:
    assert parse_scope_parameter(None) == DEFAULT_SCOPES
    assert parse_scope_parameter("  ") == DEFAULT_SCOPES
    assert parse_scope_parameter("offline_access") == DEFAULT_SCOPES
    assert parse_scope_parameter("videos:create offline_access videos:read") == ("videos:read", "videos:create")
    assert parse_scope_parameter(" ".join(reversed(INTEGRATION_SCOPES))) == INTEGRATION_SCOPES
    with pytest.raises(UnknownScopeError):
        parse_scope_parameter("videos:read admin")
    with pytest.raises(UnknownScopeError):
        parse_scope_parameter("videos:read " * 200)
    assert scope_string(["memory:read", "catalog:read"]) == "catalog:read memory:read"


def test_api_key_format_and_hash() -> None:
    generated = generate_api_key()
    assert API_KEY_PATTERN.fullmatch(generated.key)
    assert generated.key.startswith(f"{generated.prefix}_")
    assert len(generated.prefix) == len("mtl_") + 8
    assert api_key_digest(generated.key) == generated.digest
    assert len(generated.digest) == 32
    assert is_api_key(generated.key)
    assert api_key_digest(generated.key + "x") is None
    assert api_key_digest("mtl_ABCDEFGH_" + "a" * 43) is None
    assert generate_api_key().key != generated.key


@pytest.mark.parametrize(
    ("client_id", "expected"),
    [
        ("https://claude.ai/oauth/mcp-oauth-client-metadata", True),
        ("https://chatgpt.com/oauth/client.json", True),
        ("https://example.com/", False),
        ("https://example.com", False),
        ("http://example.com/client.json", False),
        ("https://example.com/client.json#x", False),
        ("https://user@example.com/client.json", False),
        ("https://example.com/../client.json", False),
        ("opaque-id", False),
    ],
)
def test_metadata_document_client_ids(client_id: str, *, expected: bool) -> None:
    assert is_document_client_id(client_id) is expected


@pytest.mark.parametrize(
    ("header", "seconds"),
    [
        (None, 300),
        ("no-store", 300),
        ("max-age=30", 300),
        ("public, max-age=3600", 3600),
        ("max-age=999999", 86400),
        ("no-cache, max-age=3600", 300),
        ("private", 300),
    ],
)
def test_metadata_cache_lifetime_is_bounded(header: str | None, seconds: int) -> None:
    assert cache_lifetime(header) == timedelta(seconds=seconds)


def test_resource_urls_are_canonicalised() -> None:
    assert canonical_resource_url("HTTPS://MCP.Example.com:443/mcp/") == "https://mcp.example.com/mcp"
    assert canonical_resource_url("https://mcp.example.com:8443/mcp") == "https://mcp.example.com:8443/mcp"
    for invalid in ("https://mcp.example.com", "https://mcp.example.com/mcp#x", "ftp://a/mcp", "https://a/mcp?x=1"):
        with pytest.raises(ValueError, match="must be"):
            canonical_resource_url(invalid)
