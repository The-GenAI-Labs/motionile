import asyncio
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from http import HTTPStatus
from typing import Any, Final, Literal, Protocol, cast
from urllib.parse import urlsplit

import httpx
import orjson

from motionile.core.http.safe_client import OutboundRequestBlockedError, ResponseTooLargeError, SafeHttpClient
from motionile.modules.integrations.exceptions import ClientDocumentError
from motionile.modules.integrations.redirects import InvalidRedirectUriError, validate_redirect_uris

type AuthMethod = Literal["none", "client_secret_post", "client_secret_basic", "private_key_jwt"]
type RegistrationType = Literal["dynamic", "metadata_document", "manual"]

PUBLIC_CLIENT: Final[AuthMethod] = "none"
BASIC_CLIENT: Final[AuthMethod] = "client_secret_basic"
PRIVATE_KEY_JWT: Final[AuthMethod] = "private_key_jwt"
REGISTRATION_AUTH_METHODS: Final[tuple[AuthMethod, ...]] = (PUBLIC_CLIENT, "client_secret_post", BASIC_CLIENT)
AUTH_METHODS: Final[tuple[AuthMethod, ...]] = (*REGISTRATION_AUTH_METHODS, PRIVATE_KEY_JWT)
SUPPORTED_GRANT_TYPES: Final = ("authorization_code", "refresh_token")
MAX_CLIENT_ID_LENGTH: Final = 2048
MAX_NAME_LENGTH: Final = 200
MAX_URI_LENGTH: Final = 2048
MAX_SOFTWARE_ID_LENGTH: Final = 255
MAX_SOFTWARE_VERSION_LENGTH: Final = 64
MAX_DOCUMENT_BYTES: Final = 64 * 1024
FETCH_TIMEOUT_SECONDS: Final = 10.0
MIN_CACHE: Final = timedelta(minutes=5)
MAX_CACHE: Final = timedelta(hours=24)
MAX_AGE_PATTERN: Final = re.compile(r"(?:^|,)\s*max-age\s*=\s*\"?(\d{1,10})\"?\s*(?:,|$)", re.IGNORECASE)
DOCUMENT_URL_PATTERN: Final = re.compile(r"^https://[^/\s]+/[^#\s]+$")
APPLICATION_TYPES: Final = frozenset({"web", "native"})
JSON_ACCEPT: Final = "application/json"
JWKS_ACCEPT: Final = "application/jwk-set+json, application/json"


@dataclass(frozen=True, slots=True)
class ClientDescription:
    name: str
    redirect_uris: tuple[str, ...]
    token_endpoint_auth_method: AuthMethod
    grant_types: tuple[str, ...] = SUPPORTED_GRANT_TYPES
    client_uri: str | None = None
    logo_uri: str | None = None
    software_id: str | None = None
    software_version: str | None = None
    jwks_uri: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict[str, Any])


@dataclass(frozen=True, slots=True)
class FetchedDocument:
    body: bytes
    cache_control: str | None


class DocumentFetcher(Protocol):
    async def fetch(self, url: str) -> FetchedDocument: ...


class RegistrationMetadataError(ValueError):
    def __init__(self, error: str, description: str) -> None:
        super().__init__(description)
        self.error = error
        self.description = description


def is_document_client_id(client_id: str) -> bool:
    if len(client_id) > MAX_CLIENT_ID_LENGTH or DOCUMENT_URL_PATTERN.fullmatch(client_id) is None:
        return False
    parts = urlsplit(client_id)
    return (
        parts.username is None
        and parts.password is None
        and parts.path not in {"", "/"}
        and "/./" not in f"{parts.path}/"
        and "/../" not in f"{parts.path}/"
    )


def cache_lifetime(cache_control: str | None) -> timedelta:
    if cache_control is None:
        return MIN_CACHE
    lowered = cache_control.lower()
    if "no-store" in lowered or "no-cache" in lowered:
        return MIN_CACHE
    match = MAX_AGE_PATTERN.search(lowered)
    if match is None:
        return MIN_CACHE
    return min(max(timedelta(seconds=int(match.group(1))), MIN_CACHE), MAX_CACHE)


def optional_text(payload: Mapping[str, object], name: str, limit: int) -> str | None:
    value = payload.get(name)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise RegistrationMetadataError("invalid_client_metadata", f"{name} must be 1 to {limit} characters")
    return value.strip()


def optional_https_uri(payload: Mapping[str, object], name: str) -> str | None:
    value = optional_text(payload, name, MAX_URI_LENGTH)
    if value is None:
        return None
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.fragment:
        raise RegistrationMetadataError("invalid_client_metadata", f"{name} must be an https URL")
    return value


def string_list(payload: Mapping[str, object], name: str) -> list[str] | None:
    value = payload.get(name)
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in cast("list[object]", value)):
        raise RegistrationMetadataError("invalid_client_metadata", f"{name} must be a list of strings")
    return cast("list[str]", value)


def redirect_uris_of(payload: Mapping[str, object]) -> tuple[str, ...]:
    uris = string_list(payload, "redirect_uris")
    if not uris:
        raise RegistrationMetadataError("invalid_redirect_uri", "redirect_uris is required")
    try:
        return validate_redirect_uris(uris)
    except InvalidRedirectUriError as error:
        raise RegistrationMetadataError("invalid_redirect_uri", str(error)) from error


def grant_types_of(payload: Mapping[str, object]) -> tuple[str, ...]:
    requested = string_list(payload, "grant_types")
    if requested is not None and "authorization_code" not in requested:
        raise RegistrationMetadataError("invalid_client_metadata", "grant_types must include authorization_code")
    response_types = string_list(payload, "response_types")
    if response_types is not None and "code" not in response_types:
        raise RegistrationMetadataError("invalid_client_metadata", "response_types must include code")
    return SUPPORTED_GRANT_TYPES


def application_type_of(payload: Mapping[str, object]) -> str | None:
    value = payload.get("application_type")
    if value is None:
        return None
    if value not in APPLICATION_TYPES:
        raise RegistrationMetadataError("invalid_client_metadata", "application_type must be web or native")
    return cast("str", value)


def registration_auth_method(payload: Mapping[str, object]) -> AuthMethod:
    value = payload.get("token_endpoint_auth_method", BASIC_CLIENT)
    if value not in REGISTRATION_AUTH_METHODS:
        raise RegistrationMetadataError(
            "invalid_client_metadata",
            "token_endpoint_auth_method must be none, client_secret_post or client_secret_basic",
        )
    return value


def describe_registration(payload: object) -> ClientDescription:
    if not isinstance(payload, dict):
        raise RegistrationMetadataError("invalid_client_metadata", "the registration request must be a JSON object")
    body = cast("dict[str, object]", payload)
    redirect_uris = redirect_uris_of(body)
    name = optional_text(body, "client_name", MAX_NAME_LENGTH) or urlsplit(redirect_uris[0]).hostname or "MCP client"
    application_type = application_type_of(body)
    return ClientDescription(
        name=name,
        redirect_uris=redirect_uris,
        token_endpoint_auth_method=registration_auth_method(body),
        grant_types=grant_types_of(body),
        client_uri=optional_https_uri(body, "client_uri"),
        logo_uri=optional_https_uri(body, "logo_uri"),
        software_id=optional_text(body, "software_id", MAX_SOFTWARE_ID_LENGTH),
        software_version=optional_text(body, "software_version", MAX_SOFTWARE_VERSION_LENGTH),
        metadata={"application_type": application_type} if application_type is not None else {},
    )


def document_auth_method(body: Mapping[str, object]) -> AuthMethod:
    method = body.get("token_endpoint_auth_method")
    supported = string_list(body, "token_endpoint_auth_methods_supported") or []
    if method == PRIVATE_KEY_JWT and body.get("jwks_uri") is not None:
        return PRIVATE_KEY_JWT
    if method in (None, PUBLIC_CLIENT) or PUBLIC_CLIENT in supported:
        return PUBLIC_CLIENT
    if method == PRIVATE_KEY_JWT:
        raise RegistrationMetadataError(
            "invalid_client_metadata", "private_key_jwt clients must publish their keys at an https jwks_uri"
        )
    raise RegistrationMetadataError(
        "invalid_client_metadata",
        "metadata document clients must use token_endpoint_auth_method none or private_key_jwt",
    )


def document_jwks_uri(body: Mapping[str, object], method: AuthMethod) -> str | None:
    if method != PRIVATE_KEY_JWT:
        return None
    uri = optional_https_uri(body, "jwks_uri")
    if uri is None:
        raise RegistrationMetadataError(
            "invalid_client_metadata", "private_key_jwt clients must publish their keys at an https jwks_uri"
        )
    return uri


def describe_document(client_id: str, body: bytes) -> ClientDescription:
    try:
        payload: object = orjson.loads(body)
    except orjson.JSONDecodeError as error:
        raise ClientDocumentError("the client metadata document is not JSON") from error
    if not isinstance(payload, dict):
        raise ClientDocumentError("the client metadata document must be a JSON object")
    document = cast("dict[str, object]", payload)
    if document.get("client_id") != client_id:
        raise ClientDocumentError("the client_id in the metadata document does not match its URL")
    try:
        name = optional_text(document, "client_name", MAX_NAME_LENGTH)
        if name is None:
            raise RegistrationMetadataError("invalid_client_metadata", "client_name is required")
        method = document_auth_method(document)
        return ClientDescription(
            name=name,
            redirect_uris=redirect_uris_of(document),
            token_endpoint_auth_method=method,
            jwks_uri=document_jwks_uri(document, method),
            grant_types=grant_types_of(document),
            client_uri=lenient_uri(document, "client_uri"),
            logo_uri=lenient_uri(document, "logo_uri"),
            software_id=lenient_text(document, "software_id", MAX_SOFTWARE_ID_LENGTH),
            software_version=lenient_text(document, "software_version", MAX_SOFTWARE_VERSION_LENGTH),
            metadata={"document": document_summary(document)},
        )
    except RegistrationMetadataError as error:
        raise ClientDocumentError(error.description) from error


def lenient_uri(document: Mapping[str, object], name: str) -> str | None:
    try:
        return optional_https_uri(document, name)
    except RegistrationMetadataError:
        return None


def lenient_text(document: Mapping[str, object], name: str, limit: int) -> str | None:
    try:
        return optional_text(document, name, limit)
    except RegistrationMetadataError:
        return None


def document_summary(document: Mapping[str, object]) -> dict[str, object]:
    kept = (
        "client_name",
        "client_uri",
        "redirect_uris",
        "grant_types",
        "response_types",
        "token_endpoint_auth_method",
        "token_endpoint_auth_methods_supported",
        "token_endpoint_auth_signing_alg",
        "jwks_uri",
        "application_type",
        "software_id",
        "software_version",
    )
    return {name: document[name] for name in kept if name in document}


class SafeDocumentFetcher:
    def __init__(
        self,
        client: SafeHttpClient,
        *,
        timeout_seconds: float = FETCH_TIMEOUT_SECONDS,
        accept: str = JSON_ACCEPT,
    ) -> None:
        self._client = client
        self._timeout_seconds = timeout_seconds
        self._accept = accept

    async def fetch(self, url: str) -> FetchedDocument:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                response = await self._client.get(url, headers={"Accept": self._accept}, max_bytes=MAX_DOCUMENT_BYTES)
        except (OutboundRequestBlockedError, ResponseTooLargeError, TimeoutError, OSError, httpx.HTTPError) as error:
            raise ClientDocumentError("the client metadata document could not be fetched") from error
        if response.status_code != HTTPStatus.OK:
            raise ClientDocumentError("the client metadata document could not be fetched")
        return FetchedDocument(body=response.content, cache_control=response.headers.get("cache-control"))
