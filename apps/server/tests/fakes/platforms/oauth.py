import base64
import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlsplit

from motionile.core.clock import Clock


@dataclass(frozen=True, slots=True)
class AuthorizationSeen:
    path: str
    client_id: str
    redirect_uri: str
    state: str
    scopes: tuple[str, ...]
    challenge: str | None
    challenge_method: str | None
    parameters: dict[str, str]


@dataclass(frozen=True, slots=True)
class Consent:
    code: str
    state: str
    redirect_uri: str


@dataclass(slots=True)
class CodeRecord:
    subject: str
    client_id: str
    redirect_uri: str
    scopes: tuple[str, ...]
    challenge: str | None


@dataclass(slots=True)
class Grant:
    subject: str
    client_id: str
    scopes: tuple[str, ...]
    access_token: str
    refresh_token: str | None
    expires_at: datetime
    revoked: bool = False
    extra: dict[str, str] = field(default_factory=dict[str, str])


def challenge_of(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def parse_authorization(
    url: str, *, client_parameter: str = "client_id", scope_separator: str = " "
) -> AuthorizationSeen:
    parts = urlsplit(url)
    parameters = dict(parse_qsl(parts.query, keep_blank_values=True))
    raw_scope = parameters.get("scope", "")
    scopes = tuple(item for item in raw_scope.split(scope_separator) if item)
    return AuthorizationSeen(
        path=f"{parts.hostname}{parts.path}",
        client_id=parameters.get(client_parameter, ""),
        redirect_uri=parameters.get("redirect_uri", ""),
        state=parameters.get("state", ""),
        scopes=scopes,
        challenge=parameters.get("code_challenge"),
        challenge_method=parameters.get("code_challenge_method"),
        parameters=parameters,
    )


class Credentials:
    def __init__(self, clock: Clock, prefix: str, *, lifetime_seconds: int = 3600) -> None:
        self.clock = clock
        self.prefix = prefix
        self.lifetime_seconds = lifetime_seconds
        self.codes: dict[str, CodeRecord] = {}
        self.grants: dict[str, Grant] = {}
        self.by_refresh: dict[str, Grant] = {}
        self.redeemed_codes: list[str] = []
        self.minted = 0

    def consent(self, seen: AuthorizationSeen, subject: str, granted: tuple[str, ...] | None = None) -> Consent:
        code = f"{self.prefix}-code-{secrets.token_hex(12)}"
        self.codes[code] = CodeRecord(
            subject=subject,
            client_id=seen.client_id,
            redirect_uri=seen.redirect_uri,
            scopes=granted if granted is not None else seen.scopes,
            challenge=seen.challenge,
        )
        return Consent(code=code, state=seen.state, redirect_uri=seen.redirect_uri)

    def redeem(self, code: str, client_id: str, redirect_uri: str, verifier: str | None) -> CodeRecord | None:
        record = self.codes.pop(code, None)
        self.redeemed_codes.append(code)
        if record is None or record.client_id != client_id or record.redirect_uri != redirect_uri:
            return None
        if record.challenge is not None and (verifier is None or challenge_of(verifier) != record.challenge):
            return None
        return record

    def mint(
        self,
        subject: str,
        client_id: str,
        scopes: tuple[str, ...],
        *,
        lifetime_seconds: int | None = None,
        with_refresh: bool = True,
    ) -> Grant:
        self.minted += 1
        lifetime = self.lifetime_seconds if lifetime_seconds is None else lifetime_seconds
        grant = Grant(
            subject=subject,
            client_id=client_id,
            scopes=scopes,
            access_token=f"{self.prefix}-access-{self.minted}-{secrets.token_hex(10)}",
            refresh_token=f"{self.prefix}-refresh-{self.minted}-{secrets.token_hex(10)}" if with_refresh else None,
            expires_at=self.clock.now() + timedelta(seconds=lifetime),
        )
        self.grants[grant.access_token] = grant
        if grant.refresh_token is not None:
            self.by_refresh[grant.refresh_token] = grant
        return grant

    def refresh(
        self, refresh_token: str, client_id: str, *, rotate: bool = False, lifetime_seconds: int | None = None
    ) -> Grant | None:
        previous = self.by_refresh.get(refresh_token)
        if previous is None or previous.revoked or previous.client_id != client_id:
            return None
        renewed = self.mint(
            previous.subject,
            previous.client_id,
            previous.scopes,
            lifetime_seconds=lifetime_seconds,
            with_refresh=rotate,
        )
        renewed.extra.update(previous.extra)
        if rotate:
            previous.revoked = True
            self.by_refresh.pop(refresh_token, None)
        else:
            renewed.refresh_token = refresh_token
            self.by_refresh[refresh_token] = renewed
        return renewed

    def lookup(self, access_token: str | None) -> Grant | None:
        if access_token is None:
            return None
        grant = self.grants.get(access_token)
        if grant is None or grant.revoked or grant.expires_at <= self.clock.now():
            return None
        return grant

    def revoke(self, token: str) -> bool:
        found = self.grants.get(token) or self.by_refresh.get(token)
        if found is None:
            return False
        found.revoked = True
        return True

    def revoke_subject(self, subject: str) -> None:
        for grant in self.grants.values():
            if grant.subject == subject:
                grant.revoked = True

    def secrets(self) -> list[str]:
        values = list(self.grants)
        values.extend(self.by_refresh)
        return values
