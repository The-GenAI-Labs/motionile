from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final, Literal
from uuid import UUID

import structlog
from starlette.requests import Request

AUTHZ_DENIED_EVENT: Final = "authz.denied"

DenialReason = Literal["permission_denied", "mfa_enrollment_required", "insufficient_scope", "unauthenticated"]

logger = structlog.get_logger("motionile.authz")


@dataclass(frozen=True)
class AuthorizationDenial:
    reason: DenialReason
    route: str
    principal_kind: str
    user_id: UUID | None = None
    permission: str | None = None
    scopes: tuple[str, ...] = field(default_factory=tuple[str, ...])
    missing_scopes: tuple[str, ...] = field(default_factory=tuple[str, ...])
    client_id: str | None = None
    grant_id: UUID | None = None
    request_id: str | None = None

    def fields(self) -> dict[str, str | list[str] | None]:
        return {
            "reason": self.reason,
            "route": self.route,
            "principal_kind": self.principal_kind,
            "user_id": str(self.user_id) if self.user_id is not None else None,
            "permission": self.permission,
            "scopes": list(self.scopes) or None,
            "missing_scopes": list(self.missing_scopes) or None,
            "client_id": self.client_id,
            "grant_id": str(self.grant_id) if self.grant_id is not None else None,
            "request_id": self.request_id,
        }


def log_authorization_denied(denial: AuthorizationDenial) -> None:
    logger.warning(AUTHZ_DENIED_EVENT, **{key: value for key, value in denial.fields().items() if value is not None})


def route_of(request: Request) -> str:
    route: object = request.scope.get("route")
    template: object = getattr(route, "path", None)
    path = template if isinstance(template, str) else request.url.path
    return f"{request.method} {path}"


def sorted_scopes(scopes: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted(set(scopes)))
