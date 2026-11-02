import re
from collections.abc import Iterable, Sequence
from typing import Final

import httpx

from motionile.engine.ai.search.models import SearchResult

UNSAFE_URL_CHARACTERS: Final = re.compile(r"[\s\\\x00-\x1f\x7f]")
LABEL: Final = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?")


def normalize_domain(value: str) -> str | None:
    candidate = value.strip().lower().removeprefix("*.").lstrip(".").rstrip(".")
    if not candidate or "/" in candidate or ":" in candidate:
        return None
    try:
        ascii_form = candidate.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    labels = ascii_form.split(".")
    if not all(LABEL.fullmatch(label) for label in labels):
        return None
    return ascii_form


def normalize_domains(values: Iterable[str]) -> frozenset[str]:
    normalized = (normalize_domain(value) for value in values)
    return frozenset(domain for domain in normalized if domain is not None)


def host_of(url: str) -> str | None:
    if UNSAFE_URL_CHARACTERS.search(url):
        return None
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        return None
    if parsed.scheme not in ("http", "https") or parsed.userinfo:
        return None
    host = parsed.raw_host.decode("ascii", errors="ignore").lower().rstrip(".")
    return host or None


def domain_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")


def matches_any(host: str, domains: frozenset[str]) -> bool:
    return any(domain_matches(host, domain) for domain in domains)


def is_url_allowed(url: str, blocklist: Iterable[str], allowlist: Iterable[str]) -> bool:
    host = host_of(url)
    if host is None:
        return False
    blocked = normalize_domains(blocklist)
    if matches_any(host, blocked):
        return False
    allowed = normalize_domains(allowlist)
    return not allowed or matches_any(host, allowed)


def filter_results(
    results: Sequence[SearchResult], blocklist: Iterable[str], allowlist: Iterable[str]
) -> list[SearchResult]:
    blocked = normalize_domains(blocklist)
    allowed = normalize_domains(allowlist)
    kept: list[SearchResult] = []
    for result in results:
        host = host_of(result.url)
        if host is None or matches_any(host, blocked):
            continue
        if allowed and not matches_any(host, allowed):
            continue
        kept.append(result)
    return kept
