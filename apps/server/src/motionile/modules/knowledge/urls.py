import httpx

from motionile.engine.ai.search.domains import host_of
from motionile.modules.knowledge.domain import MAX_URI_LENGTH
from motionile.modules.knowledge.exceptions import UrlNotAllowedError


def normalize_url(raw: str, *, allow_http: bool) -> str:
    candidate = raw.strip()
    if len(candidate) > MAX_URI_LENGTH or host_of(candidate) is None:
        raise UrlNotAllowedError("Enter a full web address that starts with https://.")
    try:
        parsed = httpx.URL(candidate)
    except httpx.InvalidURL:
        raise UrlNotAllowedError("Enter a full web address that starts with https://.") from None
    if parsed.scheme != "https" and not allow_http:
        raise UrlNotAllowedError("Only https addresses can be added.")
    normalized = str(parsed.copy_with(fragment=None))
    if len(normalized) > MAX_URI_LENGTH:
        raise UrlNotAllowedError("The web address is too long.")
    return normalized
