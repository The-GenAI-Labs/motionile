from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final
from uuid import UUID

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import BaseModel, ConfigDict, ValidationError

from motionile.core.clock import Clock
from motionile.core.ids import new_id
from motionile.core.security.jwt import JWT_LEEWAY
from motionile.modules.integrations.exceptions import InvalidTokenError
from motionile.modules.integrations.scopes import UnknownScopeError, canonical_scopes, scope_string

ACCESS_JWT_TYPES: Final = frozenset({"at+jwt", "application/at+jwt"})
ACCESS_JWT_TYPE: Final = "at+jwt"
MAX_TOKEN_LENGTH: Final = 4096


class McpAccessClaims(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    iss: str
    sub: str
    aud: str
    client_id: str
    scope: str
    gid: str
    iat: int
    exp: int
    jti: str

    @property
    def user_id(self) -> UUID:
        return UUID(self.sub)

    @property
    def grant_id(self) -> UUID:
        return UUID(self.gid)

    @property
    def token_id(self) -> UUID:
        return UUID(self.jti)

    @property
    def scopes(self) -> frozenset[str]:
        return frozenset(self.scope.split(" "))


@dataclass(frozen=True, slots=True)
class IssuedAccessToken:
    token: str
    token_id: UUID
    expires_in: int


class McpAccessTokens:
    def __init__(  # noqa: PLR0913
        self,
        *,
        keys: Mapping[str, Ed25519PrivateKey],
        current_kid: str,
        issuer: str,
        audience: str,
        lifetime_seconds: int,
        clock: Clock,
    ) -> None:
        if current_kid not in keys:
            raise ValueError("the current signing key is not in the key ring")
        self.keys = dict(keys)
        self.current_kid = current_kid
        self.issuer = issuer
        self.audience = audience
        self.lifetime_seconds = lifetime_seconds
        self.clock = clock

    def issue(self, user_id: UUID, client_id: str, scopes: Iterable[str], grant_id: UUID) -> IssuedAccessToken:
        now = int(self.clock.now().timestamp())
        token_id = new_id()
        claims = McpAccessClaims(
            iss=self.issuer,
            sub=str(user_id),
            aud=self.audience,
            client_id=client_id,
            scope=scope_string(scopes),
            gid=str(grant_id),
            iat=now,
            exp=now + self.lifetime_seconds,
            jti=str(token_id),
        )
        token = jwt.encode(
            claims.model_dump(),
            self.keys[self.current_kid],
            algorithm="EdDSA",
            headers={"kid": self.current_kid, "typ": ACCESS_JWT_TYPE},
        )
        return IssuedAccessToken(token=token, token_id=token_id, expires_in=self.lifetime_seconds)

    def decode(self, token: str, *, allow_expired: bool = False) -> McpAccessClaims:
        try:
            if len(token) > MAX_TOKEN_LENGTH:
                raise ValueError
            header = jwt.get_unverified_header(token)
            key = self.keys.get(str(header.get("kid", "")))
            if key is None or header.get("alg") != "EdDSA":
                raise ValueError
            if str(header.get("typ", "")).lower() not in ACCESS_JWT_TYPES:
                raise ValueError
            payload = jwt.decode(
                token,
                key.public_key(),
                algorithms=["EdDSA"],
                audience=self.audience,
                issuer=self.issuer,
                options={
                    "verify_exp": False,
                    "verify_iat": False,
                    "verify_nbf": False,
                    "require": list(McpAccessClaims.model_fields),
                },
            )
            claims = McpAccessClaims.model_validate(payload)
            UUID(claims.sub)
            UUID(claims.gid)
            UUID(claims.jti)
            canonical_scopes(claims.scopes)
            now = int(self.clock.now().timestamp())
            if claims.iat > now + JWT_LEEWAY or not 0 < claims.exp - claims.iat <= self.lifetime_seconds:
                raise ValueError
        except (jwt.InvalidTokenError, ValueError, ValidationError, TypeError, UnknownScopeError) as error:
            raise InvalidTokenError from error
        if not allow_expired and claims.exp <= now - JWT_LEEWAY:
            raise InvalidTokenError("The access token has expired.")
        return claims
