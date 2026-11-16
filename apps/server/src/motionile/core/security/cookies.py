from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from starlette.responses import Response

from motionile.core.config import MediaDeliveryMode, Settings

ACCESS_COOKIE = "__Secure-mo_at"
REFRESH_COOKIE = "__Secure-mo_rt"
TICKET_COOKIE = "__Secure-mo_vt"
CSRF_COOKIE = "__Secure-mo_csrf"
HINT_COOKIE = "__Secure-mo_auth"
LEGACY_CSRF_COOKIE = "mo_csrf"
LEGACY_HINT_COOKIE = "mo_auth"
OAUTH_COOKIE = "__Secure-mo_oauth"
MFA_COOKIE = "__Secure-mo_mfa"
MEDIA_COOKIES = ("CloudFront-Policy", "CloudFront-Signature", "CloudFront-Key-Pair-Id")
ACCESS_SECONDS = 900
TICKET_SECONDS = 600
MFA_TICKET_SECONDS = 300


def csrf_cookie_of(cookies: Mapping[str, str]) -> str | None:
    current = cookies.get(CSRF_COOKIE)
    return cookies.get(LEGACY_CSRF_COOKIE) if current is None else current


@dataclass(frozen=True)
class AccessCookie:
    access: str
    expires_at: datetime
    max_age: int = ACCESS_SECONDS


@dataclass(frozen=True)
class SessionCookies:
    access: str
    refresh: str
    csrf: str
    expires_at: datetime
    refresh_max_age: int
    access_max_age: int = ACCESS_SECONDS


class CookieManager:
    def __init__(self, domain: str | None, *, media_domain: str | None = None, clears_media: bool = False) -> None:
        self.domain = domain
        self.media_domain = media_domain
        self.clears_media = clears_media

    @classmethod
    def for_settings(cls, settings: Settings) -> "CookieManager":
        return cls(
            settings.auth.cookie_domain,
            media_domain=settings.media_cookie_domain,
            clears_media=settings.media.delivery_mode is MediaDeliveryMode.CLOUDFRONT,
        )

    def set_session(self, response: Response, tokens: SessionCookies) -> None:
        self.set_access(response, AccessCookie(tokens.access, tokens.expires_at, tokens.access_max_age))
        response.set_cookie(
            REFRESH_COOKIE,
            tokens.refresh,
            max_age=tokens.refresh_max_age,
            path="/v1/auth",
            secure=True,
            httponly=True,
            samesite="strict",
        )
        response.set_cookie(CSRF_COOKIE, tokens.csrf, domain=self.domain, secure=True, samesite="lax")
        response.delete_cookie(LEGACY_CSRF_COOKIE, domain=self.domain, secure=True, samesite="lax")
        self.clear_ticket(response)
        self.clear_mfa_ticket(response)

    def set_access(self, response: Response, cookie: AccessCookie) -> None:
        response.set_cookie(
            ACCESS_COOKIE,
            cookie.access,
            max_age=cookie.max_age,
            domain=self.domain,
            secure=True,
            httponly=True,
            samesite="lax",
        )
        response.set_cookie(
            HINT_COOKIE,
            str(int(cookie.expires_at.timestamp())),
            max_age=cookie.max_age,
            domain=self.domain,
            secure=True,
            samesite="lax",
        )
        response.delete_cookie(LEGACY_HINT_COOKIE, domain=self.domain, secure=True, samesite="lax")

    def set_ticket(self, response: Response, ticket: str) -> None:
        response.set_cookie(
            TICKET_COOKIE,
            ticket,
            max_age=TICKET_SECONDS,
            path="/v1/auth",
            secure=True,
            httponly=True,
            samesite="strict",
        )

    def set_mfa_ticket(self, response: Response, ticket: str) -> None:
        response.set_cookie(
            MFA_COOKIE,
            ticket,
            max_age=MFA_TICKET_SECONDS,
            path="/v1/auth",
            secure=True,
            httponly=True,
            samesite="strict",
        )

    def clear_mfa_ticket(self, response: Response) -> None:
        response.delete_cookie(MFA_COOKIE, path="/v1/auth", secure=True, httponly=True, samesite="strict")

    def set_oauth(self, response: Response, value: str) -> None:
        response.set_cookie(
            OAUTH_COOKIE, value, max_age=TICKET_SECONDS, path="/v1/auth", secure=True, httponly=True, samesite="lax"
        )

    def clear_oauth(self, response: Response) -> None:
        response.delete_cookie(OAUTH_COOKIE, path="/v1/auth", secure=True, httponly=True, samesite="lax")

    def clear_ticket(self, response: Response) -> None:
        response.delete_cookie(TICKET_COOKIE, path="/v1/auth", secure=True, httponly=True, samesite="strict")

    def clear(self, response: Response) -> None:
        response.delete_cookie(ACCESS_COOKIE, domain=self.domain, secure=True, httponly=True, samesite="lax")
        response.delete_cookie(REFRESH_COOKIE, path="/v1/auth", secure=True, httponly=True, samesite="strict")
        response.delete_cookie(CSRF_COOKIE, domain=self.domain, secure=True, samesite="lax")
        response.delete_cookie(HINT_COOKIE, domain=self.domain, secure=True, samesite="lax")
        response.delete_cookie(LEGACY_CSRF_COOKIE, domain=self.domain, secure=True, samesite="lax")
        response.delete_cookie(LEGACY_HINT_COOKIE, domain=self.domain, secure=True, samesite="lax")
        self.clear_ticket(response)
        self.clear_mfa_ticket(response)
        self.clear_oauth(response)
        self.clear_media(response)

    def clear_media(self, response: Response) -> None:
        if not self.clears_media:
            return
        for name in MEDIA_COOKIES:
            response.delete_cookie(name, domain=self.media_domain, secure=True, httponly=True, samesite="lax")
