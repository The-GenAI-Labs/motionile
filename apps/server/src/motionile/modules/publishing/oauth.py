import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from urllib.parse import urlencode
from uuid import UUID

import orjson

from motionile.core.clock import Clock
from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.exceptions import OAuthStateInvalidError

STATE_TTL = timedelta(minutes=10)
STATE_NAMESPACE = "publishing.oauth_state"
STATE_BYTES = 32
VERIFIER_BYTES = 64
MIN_VERIFIER_CHARS = 43
MAX_VERIFIER_CHARS = 128
MAX_STATE_CHARS = 128
CALLBACK_PATH = "/v1/publishing/oauth/{platform}/callback"
RESULTS_PATH = "/settings/connections"


class StateStore(Protocol):
    async def put(self, key: str, value: bytes, ttl: timedelta) -> None: ...

    async def take(self, key: str) -> bytes | None: ...

    async def peek(self, key: str) -> bytes | None: ...


class RedisStateStore:
    def __init__(self, store: RedisStore) -> None:
        self._store = store

    async def put(self, key: str, value: bytes, ttl: timedelta) -> None:
        await self._store.set(key, value, ttl=ttl)

    async def take(self, key: str) -> bytes | None:
        value = await self._store.client.getdel(key)
        if isinstance(value, str):
            return value.encode()
        return value

    async def peek(self, key: str) -> bytes | None:
        return await self._store.get(key)


@dataclass(frozen=True, slots=True)
class PkcePair:
    verifier: str
    challenge: str


def new_verifier() -> str:
    return secrets.token_urlsafe(VERIFIER_BYTES)


def challenge_for(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def new_pkce_pair() -> PkcePair:
    verifier = new_verifier()
    return PkcePair(verifier=verifier, challenge=challenge_for(verifier))


def is_valid_verifier(verifier: str) -> bool:
    return MIN_VERIFIER_CHARS <= len(verifier) <= MAX_VERIFIER_CHARS


def redirect_uri_for(base: str, platform: Platform) -> str:
    return base.rstrip("/") + CALLBACK_PATH.format(platform=platform.value)


def result_url(web_origin: str, **parameters: str) -> str:
    return f"{web_origin.rstrip('/')}{RESULTS_PATH}?{urlencode(parameters)}"


@dataclass(frozen=True, slots=True)
class OAuthState:
    user_id: UUID
    platform: Platform
    variant: str
    verifier: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class IssuedState:
    state: str
    code_challenge: str | None


def state_digest(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


class OAuthStateService:
    def __init__(self, store: StateStore, keys: RedisKeyBuilder, clock: Clock) -> None:
        self._store = store
        self._keys = keys
        self._clock = clock

    async def issue(self, user_id: UUID, platform: Platform, variant: str, *, pkce: bool) -> IssuedState:
        state = secrets.token_urlsafe(STATE_BYTES)
        pair = new_pkce_pair() if pkce else None
        payload = {
            "user_id": str(user_id),
            "platform": platform.value,
            "variant": variant,
            "verifier": pair.verifier if pair is not None else None,
            "created_at": self._clock.now().isoformat(),
        }
        await self._store.put(self._key(state), orjson.dumps(payload), STATE_TTL)
        return IssuedState(state=state, code_challenge=pair.challenge if pair is not None else None)

    async def consume(self, state: str, user_id: UUID, platform: Platform) -> OAuthState:
        if not state or len(state) > MAX_STATE_CHARS:
            raise OAuthStateInvalidError
        raw = await self._store.take(self._key(state))
        if raw is None:
            raise OAuthStateInvalidError
        payload = orjson.loads(raw)
        if payload["user_id"] != str(user_id) or payload["platform"] != platform.value:
            raise OAuthStateInvalidError
        return OAuthState(
            user_id=user_id,
            platform=platform,
            variant=str(payload["variant"]),
            verifier=payload["verifier"],
            created_at=datetime.fromisoformat(payload["created_at"]),
        )

    def _key(self, state: str) -> str:
        return self._keys.key(STATE_NAMESPACE, state_digest(state))
