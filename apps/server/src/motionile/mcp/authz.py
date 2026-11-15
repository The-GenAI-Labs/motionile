from collections.abc import Iterable

from motionile.core.security.denials import AuthorizationDenial, log_authorization_denied, sorted_scopes
from motionile.mcp.principal import McpPrincipal
from motionile.mcp.scopes import missing_scopes


def mcp_route(method: str | None, name: str | None) -> str:
    return " ".join(part for part in ("mcp", method or "unknown", name) if part)


def log_scope_denied(
    principal: McpPrincipal, *, route: str, required: Iterable[str], request_id: str | None = None
) -> None:
    needed = sorted_scopes(required)
    log_authorization_denied(
        AuthorizationDenial(
            reason="insufficient_scope",
            route=route,
            principal_kind=principal.kind,
            user_id=principal.user_id,
            scopes=needed,
            missing_scopes=sorted_scopes(missing_scopes(principal.scopes, needed)),
            client_id=principal.client_id,
            grant_id=principal.grant_id,
            request_id=request_id,
        )
    )
