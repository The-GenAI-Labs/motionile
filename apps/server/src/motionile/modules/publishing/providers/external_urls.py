import ipaddress
from typing import Final
from urllib.parse import urlsplit

MAX_EXTERNAL_URL_CHARS: Final = 2048
HTTPS_PORT: Final = 443


def safe_external_url(url: str | None, site_host: str | None = None, *other_hosts: str) -> str | None:
    if not url or len(url) > MAX_EXTERNAL_URL_CHARS or has_unsafe_character(url):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or "." not in host or parts.username is not None or parts.password is not None:
        return None
    if "@" in parts.netloc or port not in (None, HTTPS_PORT) or is_ip_literal(host):
        return None
    if site_host is not None and host not in {name.lower() for name in (site_host, *other_hosts)}:
        return None
    return url


def has_unsafe_character(url: str) -> bool:
    return any(not character.isprintable() or character.isspace() for character in url)


def is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True
