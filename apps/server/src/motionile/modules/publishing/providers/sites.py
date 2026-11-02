import re
from urllib.parse import urlsplit

from motionile.core.http.safe_client import literal_address

MAX_SITE_URL_CHARS = 255
MAX_SITE_HOST_CHARS = 253
MAX_SITE_PATH_CHARS = 200
LABEL_PATTERN = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
MIN_HOST_LABELS = 2
HTTPS_PORT = 443
BLOCKED_HOST_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".corp", ".intranet")


class InvalidSiteUrlError(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def normalize_site_url(value: str) -> str:
    candidate = value.strip()
    if not candidate or len(candidate) > MAX_SITE_URL_CHARS:
        raise InvalidSiteUrlError("site_url_length")
    try:
        parts = urlsplit(candidate)
        port = parts.port
    except ValueError as error:
        raise InvalidSiteUrlError("site_url_malformed") from error
    if parts.scheme != "https":
        raise InvalidSiteUrlError("site_url_not_https")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise InvalidSiteUrlError("site_url_credentials")
    if parts.query or parts.fragment:
        raise InvalidSiteUrlError("site_url_query")
    if port not in (None, HTTPS_PORT):
        raise InvalidSiteUrlError("site_url_port")
    host = (parts.hostname or "").lower().rstrip(".")
    validate_host(host)
    segments = [segment for segment in parts.path.split("/") if segment]
    if any(segment in {".", ".."} or "%" in segment or "\\" in segment for segment in segments):
        raise InvalidSiteUrlError("site_url_path")
    normalized_path = "/" + "/".join(segments) if segments else ""
    if len(normalized_path) > MAX_SITE_PATH_CHARS:
        raise InvalidSiteUrlError("site_url_length")
    return f"https://{host}{normalized_path}"


def validate_host(host: str) -> None:
    if not host or len(host) > MAX_SITE_HOST_CHARS:
        raise InvalidSiteUrlError("site_url_host")
    if literal_address(host) is not None:
        raise InvalidSiteUrlError("site_url_ip_literal")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as error:
        raise InvalidSiteUrlError("site_url_host") from error
    labels = host.split(".")
    if len(labels) < MIN_HOST_LABELS or host == "localhost" or host.endswith(BLOCKED_HOST_SUFFIXES):
        raise InvalidSiteUrlError("site_url_internal_host")
    if not all(LABEL_PATTERN.fullmatch(label) for label in labels):
        raise InvalidSiteUrlError("site_url_host")
