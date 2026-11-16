import hashlib
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Final, Protocol, cast

import jwt
import orjson
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from jwt.types import Options

from motionile.core.clock import Clock
from motionile.core.redis import RedisStore
from motionile.modules.integrations.client_metadata import DocumentFetcher, cache_lifetime
from motionile.modules.integrations.exceptions import ClientDocumentError, InvalidClientError
from motionile.modules.integrations.models import McpClient

JWT_BEARER_ASSERTION: Final = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
ASSERTION_ALGORITHMS: Final = ("ES256", "RS256", "EdDSA")
KEY_TYPES: Final = {"ES256": "EC", "RS256": "RSA", "EdDSA": "OKP"}
KEY_CURVES: Final = {"ES256": "P-256", "EdDSA": "Ed25519"}
REQUIRED_CLAIMS: Final = ["iss", "sub", "aud", "exp", "iat", "jti"]
PRIVATE_MEMBERS: Final = frozenset({"d", "p", "q", "dp", "dq", "qi", "oth", "k"})
MAX_ASSERTION_LENGTH: Final = 8192
MAX_ASSERTION_LIFETIME_SECONDS: Final = 300
ASSERTION_LEEWAY_SECONDS: Final = 5
MAX_JTI_LENGTH: Final = 256
MAX_JWKS_KEYS: Final = 20
MIN_RSA_BITS: Final = 2048
JWKS_NAMESPACE: Final = "integrations.jwks"
JWKS_REFRESH_NAMESPACE: Final = "integrations.jwks_refresh"
JTI_NAMESPACE: Final = "integrations.assertion_jti"
JWKS_REFRESH_INTERVAL: Final = timedelta(minutes=1)
MAX_KEY_SET_LIFETIME: Final = timedelta(hours=1)
UNAVAILABLE_KEY_SET: Final = b"unavailable"
UNAVAILABLE_KEY_SET_TTL: Final = timedelta(minutes=1)
ASSERTION_TYPES: Final = frozenset({"client-authentication+jwt", "JWT"})

type Jwk = Mapping[str, object]


class AssertionVerifier(Protocol):
    async def verify(self, client: McpClient, assertion: str) -> None: ...


def rejected(description: str) -> InvalidClientError:
    return InvalidClientError(f"The client assertion was refused: {description}.")


def parse_jwks(body: bytes) -> list[Jwk]:
    try:
        document: object = orjson.loads(body)
    except orjson.JSONDecodeError:
        raise rejected("the key set is not JSON") from None
    if not isinstance(document, dict):
        raise rejected("the key set is not a JSON object")
    keys = cast("dict[str, object]", document).get("keys")
    if not isinstance(keys, list):
        raise rejected("the key set has no keys")
    entries = cast("list[object]", keys)
    if len(entries) > MAX_JWKS_KEYS:
        raise rejected("the key set holds too many keys")
    return [cast("Jwk", entry) for entry in entries if isinstance(entry, dict)]


def usable_for(jwk: Jwk, algorithm: str, kid: str | None) -> bool:
    if kid is not None and jwk.get("kid") != kid:
        return False
    if jwk.get("kty") != KEY_TYPES[algorithm] or PRIVATE_MEMBERS & set(jwk):
        return False
    if "alg" in jwk and jwk["alg"] != algorithm:
        return False
    if "use" in jwk and jwk["use"] != "sig":
        return False
    operations = jwk.get("key_ops")
    if operations is not None and (not isinstance(operations, list) or "verify" not in operations):
        return False
    curve = KEY_CURVES.get(algorithm)
    return curve is None or jwk.get("crv") == curve


def signing_key(keys: Sequence[Jwk], algorithm: str, kid: str | None) -> jwt.PyJWK | None:
    candidates = [jwk for jwk in keys if usable_for(jwk, algorithm, kid)]
    if len(candidates) != 1:
        return None
    try:
        key = jwt.PyJWK(dict(candidates[0]), algorithm=algorithm)
    except (jwt.PyJWKError, jwt.InvalidKeyError, ValueError, TypeError):
        return None
    if isinstance(key.key, RSAPublicKey) and key.key.key_size < MIN_RSA_BITS:
        return None
    return key


def claimed_int(claims: Mapping[str, object], name: str) -> int:
    value = claims.get(name)
    if not isinstance(value, int) or isinstance(value, bool):
        raise rejected(f"{name} must be a number")
    return value


class ClientKeys:
    def __init__(self, fetcher: DocumentFetcher, redis: RedisStore) -> None:
        self.fetcher = fetcher
        self.redis = redis

    def key(self, namespace: str, uri: str) -> str:
        return self.redis.keys.key(namespace, hashlib.sha256(uri.encode()).hexdigest())

    async def cached(self, uri: str) -> list[Jwk] | None:
        raw = await self.redis.get(self.key(JWKS_NAMESPACE, uri))
        if raw is None:
            return None
        if raw == UNAVAILABLE_KEY_SET:
            raise rejected("the key set could not be fetched")
        return parse_jwks(raw)

    async def keys(self, uri: str, *, refresh: bool) -> list[Jwk]:
        cached = await self.cached(uri)
        if cached is not None and not refresh:
            return cached
        if not await self.redis.set_if_absent(self.key(JWKS_REFRESH_NAMESPACE, uri), "1", ttl=JWKS_REFRESH_INTERVAL):
            if cached is None:
                raise rejected("the key set is not available yet")
            return cached
        return await self.fetched(uri, cached)

    async def fetched(self, uri: str, cached: list[Jwk] | None) -> list[Jwk]:
        try:
            document = await self.fetcher.fetch(uri)
            keys = parse_jwks(document.body)
        except (ClientDocumentError, InvalidClientError):
            if cached is None:
                await self.redis.set(self.key(JWKS_NAMESPACE, uri), UNAVAILABLE_KEY_SET, ttl=UNAVAILABLE_KEY_SET_TTL)
            raise rejected("the key set could not be fetched") from None
        lifetime = min(cache_lifetime(document.cache_control), MAX_KEY_SET_LIFETIME)
        await self.redis.set(self.key(JWKS_NAMESPACE, uri), document.body, ttl=lifetime)
        return keys


def checked_claims(claims: Mapping[str, object], client_id: str, now: int) -> None:
    if claims.get("iss") != client_id or claims.get("sub") != client_id:
        raise rejected("iss and sub must be the client_id")
    issued, expires = claimed_int(claims, "iat"), claimed_int(claims, "exp")
    if issued > now + ASSERTION_LEEWAY_SECONDS:
        raise rejected("it was issued in the future")
    if expires <= now - ASSERTION_LEEWAY_SECONDS:
        raise rejected("it has expired")
    if not 0 < expires - issued <= MAX_ASSERTION_LIFETIME_SECONDS:
        raise rejected("it may be valid for at most five minutes")
    not_before = claims.get("nbf")
    if not_before is not None and (not isinstance(not_before, int) or not_before > now + ASSERTION_LEEWAY_SECONDS):
        raise rejected("it is not valid yet")
    jti = claims.get("jti")
    if not isinstance(jti, str) or not 0 < len(jti) <= MAX_JTI_LENGTH:
        raise rejected("jti must be a string of at most 256 characters")


class ClientAssertions:
    def __init__(self, keys: ClientKeys, redis: RedisStore, clock: Clock, issuer: str) -> None:
        self.keys = keys
        self.redis = redis
        self.clock = clock
        self.issuer = issuer

    async def verify(self, client: McpClient, assertion: str) -> None:
        if client.jwks_uri is None or not assertion or len(assertion) > MAX_ASSERTION_LENGTH:
            raise rejected("it is missing or too long")
        try:
            header = jwt.get_unverified_header(assertion)
        except jwt.InvalidTokenError:
            raise rejected("it is not a JWT") from None
        algorithm = header.get("alg")
        if algorithm not in ASSERTION_ALGORITHMS:
            raise rejected("only ES256, RS256 and EdDSA signatures are accepted")
        if "typ" in header and header["typ"] not in ASSERTION_TYPES:
            raise rejected("typ must be client-authentication+jwt or JWT")
        kid = header.get("kid")
        if kid is not None and not isinstance(kid, str):
            raise rejected("kid must be a string")
        self.decode(assertion, None, str(algorithm), client.client_id)
        key = await self.key_for(client.jwks_uri, str(algorithm), kid)
        claims = self.decode(assertion, key, str(algorithm), client.client_id)
        await self.consume(client, claims)

    async def key_for(self, uri: str, algorithm: str, kid: str | None) -> jwt.PyJWK:
        key = signing_key(await self.keys.keys(uri, refresh=False), algorithm, kid)
        if key is None:
            key = signing_key(await self.keys.keys(uri, refresh=True), algorithm, kid)
        if key is None:
            raise rejected("no matching signing key was found")
        return key

    def decode(self, assertion: str, key: jwt.PyJWK | None, algorithm: str, client_id: str) -> dict[str, object]:
        options: Options = {
            "require": REQUIRED_CLAIMS,
            "strict_aud": True,
            "verify_signature": key is not None,
            "verify_aud": True,
            "verify_iss": True,
            "verify_exp": False,
            "verify_iat": False,
            "verify_nbf": False,
        }
        try:
            claims: dict[str, object] = jwt.decode(
                assertion,
                key.key if key is not None else "",
                algorithms=[algorithm],
                audience=self.issuer,
                issuer=client_id,
                options=options,
            )
        except jwt.InvalidTokenError:
            raise rejected("the signature or the claims are invalid") from None
        checked_claims(claims, client_id, int(self.clock.now().timestamp()))
        return claims

    async def consume(self, client: McpClient, claims: Mapping[str, object]) -> None:
        jti = str(claims["jti"])
        expires = claimed_int(claims, "exp")
        remaining = expires + ASSERTION_LEEWAY_SECONDS - int(self.clock.now().timestamp())
        key = self.redis.keys.key(JTI_NAMESPACE, client.id, hashlib.sha256(jti.encode()).hexdigest())
        if not await self.redis.set_if_absent(key, "1", ttl=timedelta(seconds=max(remaining, 1))):
            raise rejected("it was already used")
