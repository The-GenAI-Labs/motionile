import hashlib
from datetime import timedelta
from typing import Final
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
import structlog

from motionile.core.http.safe_client import OutboundRequestBlockedError, ResponseTooLargeError
from motionile.modules.knowledge.ports import HttpGetter, KeyValueStore

logger = structlog.get_logger(__name__)

ROBOTS_NAMESPACE: Final = "knowledge.robots"
ROBOTS_PATH: Final = "/robots.txt"
CACHE_TTL: Final = timedelta(hours=1)
UNREACHABLE_TTL: Final = timedelta(minutes=2)
MAX_ROBOTS_CHARACTERS: Final = 500_000
MAX_ROBOTS_BYTES: Final = 2_097_152
DISALLOW_ALL: Final = "User-agent: *\nDisallow: /\n"
HTTP_OK: Final = 200
HTTP_CLIENT_ERROR: Final = 400
HTTP_SERVER_ERROR: Final = 500
UNREACHABLE_MARKER: Final = b"\x00unreachable"


def agent_token(user_agent: str) -> str:
    return user_agent.split("/", 1)[0].split(" ", 1)[0].strip() or user_agent


def origin_of(url: str) -> str | None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc.lower()}"


class RobotsPolicy:
    def __init__(self, client: HttpGetter, store: KeyValueStore, user_agent: str) -> None:
        self._client = client
        self._store = store
        self._user_agent = user_agent
        self._token = agent_token(user_agent)

    async def allows(self, url: str) -> bool:
        origin = origin_of(url)
        if origin is None:
            return False
        body = await self._rules(origin)
        if body is None:
            return True
        parser = RobotFileParser()
        parser.parse(body.splitlines())
        parser.modified()
        return parser.can_fetch(self._token, url)

    async def _rules(self, origin: str) -> str | None:
        key = self._store.keys.key(ROBOTS_NAMESPACE, hashlib.sha256(origin.encode()).hexdigest()[:32])
        cached = await self._store.get(key)
        if cached is not None:
            return None if cached == UNREACHABLE_MARKER else cached.decode("utf-8", errors="replace")
        body, ttl = await self._download(origin)
        stored = UNREACHABLE_MARKER if body is None else body.encode("utf-8")
        await self._store.set(key, stored, ttl=ttl)
        return body

    async def _download(self, origin: str) -> tuple[str | None, timedelta]:
        try:
            response = await self._client.get(
                origin + ROBOTS_PATH, headers={"User-Agent": self._user_agent}, max_bytes=MAX_ROBOTS_BYTES
            )
        except ResponseTooLargeError:
            logger.warning("knowledge.robots_too_large", origin=origin)
            return DISALLOW_ALL, UNREACHABLE_TTL
        except (OutboundRequestBlockedError, httpx.HTTPError, OSError) as error:
            logger.warning("knowledge.robots_unreachable", origin=origin, error=type(error).__name__)
            return None, UNREACHABLE_TTL
        if response.status_code == HTTP_OK:
            return response.content.decode("utf-8", errors="replace")[:MAX_ROBOTS_CHARACTERS], CACHE_TTL
        if HTTP_CLIENT_ERROR <= response.status_code < HTTP_SERVER_ERROR:
            return "", CACHE_TTL
        logger.warning("knowledge.robots_unreachable", origin=origin, status=response.status_code)
        return None, UNREACHABLE_TTL
