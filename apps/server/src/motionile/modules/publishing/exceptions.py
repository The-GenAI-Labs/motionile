from http import HTTPStatus

from motionile.core.errors import (
    AppError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
    ValidationAppError,
)


class PlatformNotEnabledError(ConflictError):
    default_code = "platform_not_enabled"
    title = "Publishing to this platform is not available yet"


class PlatformNotConfiguredError(ServiceUnavailableError):
    default_code = "platform_not_configured"
    title = "This platform is not configured"


class ConnectionKindMismatchError(ValidationAppError):
    default_code = "connection_kind_mismatch"
    title = "This platform connects a different way"


class UnknownVariantError(ValidationAppError):
    default_code = "connection_variant_unknown"
    title = "Unknown connection variant"


class CredentialFieldsInvalidError(ValidationAppError):
    default_code = "credential_fields_invalid"
    title = "The credential fields are not valid"


class ConnectionRejectedError(ValidationAppError):
    default_code = "connection_rejected"
    title = "The platform did not accept the connection"


class PlatformUnavailableError(AppError):
    status_code = HTTPStatus.BAD_GATEWAY
    default_code = "platform_unavailable"
    title = "The platform is unavailable"


class AccountNotFoundError(NotFoundError):
    default_code = "account_not_found"
    title = "Account not found"


class AccountLimitReachedError(ConflictError):
    default_code = "account_limit_reached"
    title = "Connected account limit reached"


class AccountNotConnectedError(ConflictError):
    default_code = "account_not_connected"
    title = "The account is not connected"


class CredentialsUnreadableError(ConflictError):
    default_code = "credentials_unreadable"
    title = "The stored credentials cannot be read; reconnect the account"


class OAuthStateInvalidError(BadRequestError):
    default_code = "oauth_state_invalid"
    title = "The connection request is invalid or expired"


class SelectionNotFoundError(NotFoundError):
    default_code = "selection_not_found"
    title = "Selection not found or expired"


class SelectionInvalidError(ValidationAppError):
    default_code = "selection_invalid"
    title = "The selected accounts are not valid"


class PlatformSpecNotFoundError(NotFoundError):
    default_code = "platform_spec_not_found"
    title = "Platform specification not found"


class PlatformSpecVersionConflictError(ConflictError):
    default_code = "platform_spec_version_conflict"
    title = "The platform specification changed"


class PlatformSpecUpdateEmptyError(ValidationAppError):
    default_code = "platform_spec_update_empty"
    title = "Nothing to update"


class PlatformSpecInvalidError(ValidationAppError):
    default_code = "platform_spec_invalid"
    title = "The platform specification is not valid"
