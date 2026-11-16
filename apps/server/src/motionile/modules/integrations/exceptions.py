from collections.abc import Mapping
from http import HTTPStatus

from motionile.core.errors import ConflictError, ForbiddenError, NotFoundError, UnauthorizedError, ValidationAppError


class InvalidTokenError(UnauthorizedError):
    default_code = "invalid_token"
    title = "Invalid or expired access token"


class DailyLimitExceededError(ForbiddenError):
    default_code = "daily_limit_exceeded"
    title = "Daily credit limit reached"

    def __init__(self, remaining: int) -> None:
        super().__init__(
            f"This connection may spend {remaining} more credits in the current 24 hours.",
            extensions={"remaining": remaining},
        )
        self.remaining = remaining


class OAuthProtocolError(Exception):
    def __init__(
        self,
        error: str,
        description: str | None = None,
        *,
        status: int = HTTPStatus.BAD_REQUEST,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(description or error)
        self.error = error
        self.description = description
        self.status = status
        self.headers = dict(headers or {})


class InvalidClientError(OAuthProtocolError):
    def __init__(self, description: str = "Client authentication failed.") -> None:
        super().__init__(
            "invalid_client",
            description,
            status=HTTPStatus.UNAUTHORIZED,
            headers={"WWW-Authenticate": 'Basic realm="motionile"'},
        )


class AuthorizationRequestError(Exception):
    def __init__(self, error: str, description: str, *, redirectable: bool) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.redirectable = redirectable


class ClientDocumentError(Exception):
    def __init__(self, description: str) -> None:
        super().__init__(description)
        self.description = description


class ConsentRequestNotFoundError(NotFoundError):
    default_code = "oauth_request_not_found"
    title = "Authorization request not found or expired"


class GrantNotFoundError(NotFoundError):
    default_code = "integration_grant_not_found"
    title = "Connected client not found"


class ApiKeyNotFoundError(NotFoundError):
    default_code = "api_key_not_found"
    title = "API key not found"


class ClientNotFoundError(NotFoundError):
    default_code = "mcp_client_not_found"
    title = "MCP client not found"


class ClientBlockedError(ForbiddenError):
    default_code = "mcp_client_blocked"
    title = "This client has been blocked"


class ApiKeyLimitReachedError(ConflictError):
    default_code = "api_key_limit_reached"
    title = "API key limit reached"


class GrantLimitReachedError(ConflictError):
    default_code = "integration_grant_limit_reached"
    title = "Connected client limit reached"


class ClientStateConflictError(ConflictError):
    default_code = "mcp_client_state_conflict"
    title = "The client is already in that state"


class ScopeNotRequestedError(ValidationAppError):
    default_code = "scope_not_requested"
    title = "Scope was not requested by the client"


class ScopeNotAllowedError(ValidationAppError):
    default_code = "scope_not_allowed"
    title = "Scope is not allowed for this client"


class DailyCreditLimitTooHighError(ValidationAppError):
    default_code = "daily_credit_limit_too_high"
    title = "Daily credit limit is above the allowed maximum"


class ApiKeyExpiryInvalidError(ValidationAppError):
    default_code = "api_key_expiry_invalid"
    title = "API key expiry must be in the future and within one year"


class RedirectUriInvalidError(ValidationAppError):
    default_code = "redirect_uri_invalid"
    title = "Redirect URI is not allowed"
