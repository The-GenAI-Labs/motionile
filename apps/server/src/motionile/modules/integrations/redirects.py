from collections.abc import Sequence
from typing import Final
from urllib.parse import SplitResult, urlsplit

MAX_REDIRECT_URI_LENGTH: Final = 2048
MAX_REDIRECT_URIS: Final = 20
LOOPBACK_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1"})


class InvalidRedirectUriError(ValueError):
    pass


def split_uri(uri: str) -> SplitResult:
    if not uri or len(uri) > MAX_REDIRECT_URI_LENGTH or not uri.isprintable() or any(c.isspace() for c in uri):
        raise InvalidRedirectUriError("redirect URIs must be 1 to 2048 printable characters without spaces")
    if "#" in uri:
        raise InvalidRedirectUriError("redirect URIs must not contain a fragment")
    try:
        parts = urlsplit(uri)
        port = parts.port
    except ValueError as error:
        raise InvalidRedirectUriError("redirect URI is malformed") from error
    if port == 0:
        raise InvalidRedirectUriError("redirect URI is malformed")
    if parts.username is not None or parts.password is not None:
        raise InvalidRedirectUriError("redirect URIs must not contain credentials")
    if not parts.hostname:
        raise InvalidRedirectUriError("redirect URIs need a host")
    return parts


def is_loopback(parts: SplitResult) -> bool:
    return parts.scheme == "http" and (parts.hostname or "") in LOOPBACK_HOSTS


def validate_redirect_uri(uri: str) -> str:
    parts = split_uri(uri)
    if parts.scheme == "https" or is_loopback(parts):
        return uri
    raise InvalidRedirectUriError("redirect URIs must use https, or http on a loopback address")


def validate_redirect_uris(uris: Sequence[str]) -> tuple[str, ...]:
    if not 1 <= len(uris) <= MAX_REDIRECT_URIS:
        raise InvalidRedirectUriError("register between 1 and 20 redirect URIs")
    validated = tuple(validate_redirect_uri(uri) for uri in uris)
    if len(set(validated)) != len(validated):
        raise InvalidRedirectUriError("redirect URIs must be unique")
    return validated


def loopback_matches(registered: SplitResult, requested: SplitResult) -> bool:
    return (
        is_loopback(registered)
        and is_loopback(requested)
        and registered.hostname == requested.hostname
        and registered.path == requested.path
        and registered.query == requested.query
    )


def redirect_matches(registered: Sequence[str], requested: str) -> bool:
    try:
        wanted = split_uri(requested)
    except InvalidRedirectUriError:
        return False
    if wanted.scheme != "https" and not is_loopback(wanted):
        return False
    for candidate in registered:
        if candidate == requested:
            return True
        try:
            if loopback_matches(split_uri(candidate), wanted):
                return True
        except InvalidRedirectUriError:
            continue
    return False


def host_of(uri: str) -> str:
    parts = urlsplit(uri)
    host = parts.hostname or ""
    return f"[{host}]" if ":" in host else host


def only_loopback(uris: Sequence[str]) -> bool:
    return all(is_loopback(urlsplit(uri)) for uri in uris)
