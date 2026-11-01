import asyncio
from dataclasses import dataclass
from typing import Final, Protocol
from urllib.parse import urlsplit

import httpx
import structlog

from motionile.core.http.safe_client import OutboundRequestBlockedError, ResponseTooLargeError
from motionile.core.ratelimit.limiter import RateLimitDecision, RateLimitIdentity
from motionile.core.ratelimit.policies import MINUTE, RateLimitPolicy, RateLimitRule, RateLimitScope
from motionile.engine.ai.search.domains import is_url_allowed
from motionile.modules.knowledge.domain import FailureCode, IngestFailure
from motionile.modules.knowledge.ports import HttpGetter, Sleep
from motionile.modules.knowledge.robots import RobotsPolicy

logger = structlog.get_logger(__name__)

HTTP_OK: Final = 200
LOGIN_STATUSES: Final = frozenset({401, 402, 403, 407})
MAX_WAIT_SECONDS: Final = 20
POLICY_NAME: Final = "knowledge.fetch"
ACCEPT: Final = "text/html,application/xhtml+xml,application/pdf,text/plain,text/markdown;q=0.9,*/*;q=0.1"


@dataclass(frozen=True, slots=True)
class FetchLimits:
    timeout_seconds: int
    max_bytes: int
    per_minute: int
    patience: int = 3
    blocklist: tuple[str, ...] = ()
    allowlist: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FetchedPage:
    requested_url: str
    final_url: str
    content: bytes
    content_type: str | None


class DomainLimiter(Protocol):
    async def acquire(self, domain: str, *, per_minute: int, patience: int) -> None: ...


class LimitChecker(Protocol):
    async def check(self, policy: RateLimitPolicy, identity: RateLimitIdentity) -> RateLimitDecision | None: ...


class RedisDomainLimiter:
    def __init__(self, limiter: LimitChecker, sleep: Sleep = asyncio.sleep) -> None:
        self._limiter = limiter
        self._sleep = sleep

    async def acquire(self, domain: str, *, per_minute: int, patience: int) -> None:
        policy = RateLimitPolicy(POLICY_NAME, (RateLimitRule(per_minute, MINUTE, RateLimitScope.IDENTIFIER),))
        identity = RateLimitIdentity(identifier=domain)
        for attempt in range(patience + 1):
            decision = await self._limiter.check(policy, identity)
            if decision is None or decision.allowed:
                return
            if attempt == patience:
                break
            await self._sleep(min(max(decision.reset_seconds, 1), MAX_WAIT_SECONDS))
        raise IngestFailure(FailureCode.DOMAIN_BUSY)


def domain_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def declared_type(headers: httpx.Headers) -> str | None:
    value = headers.get("content-type")
    return value.split(";", 1)[0].strip().lower()[:255] if value else None


class PageFetcher:
    def __init__(self, client: HttpGetter, robots: RobotsPolicy, limiter: DomainLimiter, user_agent: str) -> None:
        self._client = client
        self._robots = robots
        self._limiter = limiter
        self._user_agent = user_agent

    async def fetch(self, url: str, limits: FetchLimits) -> FetchedPage:
        domain = domain_of(url)
        if not domain:
            raise IngestFailure(FailureCode.URL_BLOCKED)
        if not await self._robots.allows(url):
            raise IngestFailure(FailureCode.ROBOTS_DISALLOWED)
        await self._limiter.acquire(domain, per_minute=limits.per_minute, patience=limits.patience)
        page = await self._download(url, limits)
        self._check_destination(page, limits)
        final_domain = domain_of(page.final_url)
        if final_domain != domain and not await self._robots.allows(page.final_url):
            raise IngestFailure(FailureCode.ROBOTS_DISALLOWED)
        return page

    @staticmethod
    def _check_destination(page: FetchedPage, limits: FetchLimits) -> None:
        if not (limits.blocklist or limits.allowlist):
            return
        if not is_url_allowed(page.final_url, limits.blocklist, limits.allowlist):
            logger.info("knowledge.fetch_redirect_blocked", domain=domain_of(page.final_url))
            raise IngestFailure(FailureCode.URL_BLOCKED)

    async def _download(self, url: str, limits: FetchLimits) -> FetchedPage:
        headers = {"User-Agent": self._user_agent, "Accept": ACCEPT}
        try:
            async with asyncio.timeout(limits.timeout_seconds):
                response = await self._client.get(url, headers=headers, max_bytes=limits.max_bytes)
        except TimeoutError:
            raise IngestFailure(FailureCode.FETCH_TIMEOUT) from None
        except OutboundRequestBlockedError as error:
            logger.info("knowledge.fetch_blocked", domain=domain_of(url), reason=error.reason)
            raise IngestFailure(FailureCode.URL_BLOCKED) from None
        except ResponseTooLargeError:
            raise IngestFailure(FailureCode.CONTENT_TOO_LARGE) from None
        except (httpx.HTTPError, OSError) as error:
            logger.info("knowledge.fetch_failed", domain=domain_of(url), error=type(error).__name__)
            raise IngestFailure(FailureCode.FETCH_FAILED) from None
        if response.status_code in LOGIN_STATUSES:
            raise IngestFailure(FailureCode.LOGIN_WALL)
        if response.status_code != HTTP_OK:
            logger.info("knowledge.fetch_status", domain=domain_of(url), status=response.status_code)
            raise IngestFailure(FailureCode.FETCH_FAILED)
        if len(response.content) > limits.max_bytes:
            raise IngestFailure(FailureCode.CONTENT_TOO_LARGE)
        return FetchedPage(url, response.url, response.content, declared_type(response.headers))
