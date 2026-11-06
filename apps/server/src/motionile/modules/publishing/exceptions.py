from http import HTTPStatus

from motionile.core.errors import (
    AppError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    ServiceUnavailableError,
    UnauthorizedError,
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


class AccountNeedsReconnectError(ConflictError):
    default_code = "account_needs_reconnect"
    title = "The account must be reconnected"


class AccountRefreshUnavailableError(AppError):
    status_code = HTTPStatus.BAD_GATEWAY
    default_code = "account_refresh_unavailable"
    title = "The platform could not renew the access in time"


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


class PublicationNotFoundError(NotFoundError):
    default_code = "publication_not_found"
    title = "Publication not found"


class PublicationTargetNotFoundError(NotFoundError):
    default_code = "publication_target_not_found"
    title = "Publication target not found"


class PublicationJobNotFoundError(NotFoundError):
    default_code = "job_not_found"
    title = "Job not found"


class JobNotPublishableError(ConflictError):
    default_code = "job_not_publishable"
    title = "Only a finished video can be published"


class PublicationTargetsInvalidError(ValidationAppError):
    default_code = "publication_targets_invalid"
    title = "The publication targets are not valid"


class PublicationScheduleInvalidError(ValidationAppError):
    default_code = "publication_schedule_invalid"
    title = "The schedule is not valid"


class PublicationNotEditableError(ConflictError):
    default_code = "publication_not_editable"
    title = "Only a draft publication can be edited"


class PublicationNotPublishableError(ConflictError):
    default_code = "publication_not_publishable"
    title = "Only a draft publication can be published"


class PublicationNotCancellableError(ConflictError):
    default_code = "publication_not_cancellable"
    title = "Only a draft or scheduled publication can be cancelled"


class PublicationInvalidError(ValidationAppError):
    default_code = "publication_invalid"
    title = "The publication cannot be published yet"


class PublicationInsufficientCreditsError(AppError):
    status_code = HTTPStatus.PAYMENT_REQUIRED
    default_code = "insufficient_credits"
    title = "Insufficient credits"

    def __init__(self, *, available: int, required: int) -> None:
        super().__init__(
            "The wallet does not hold enough available credits for this publication.",
            extensions={"available": available, "required": required, "shortfall": max(0, required - available)},
        )


class PublicationMaxCreditsExceededError(ConflictError):
    default_code = "max_credits_exceeded"
    title = "Publishing costs more than allowed"

    def __init__(self, *, estimate: int, max_credits: int) -> None:
        super().__init__(
            "Publishing costs more credits than the caller allowed; nothing was reserved.",
            extensions={"estimate": estimate, "maxCredits": max_credits},
        )


class JobHasActivePublicationError(ConflictError):
    default_code = "job_has_active_publication"
    title = "The video is being published"

    def __init__(self) -> None:
        super().__init__("Cancel or wait for the scheduled or running publication before deleting this video.")


class TargetNotRetryableError(ConflictError):
    default_code = "target_not_retryable"
    title = "This target cannot be retried now"


class TargetNotResolvableError(ConflictError):
    default_code = "target_not_resolvable"
    title = "Only a target with an unknown outcome can be resolved"


class TargetNotReprocessableError(ConflictError):
    default_code = "target_not_reprocessable"
    title = "This target cannot be reprocessed"


class SignedRequestMissingError(BadRequestError):
    default_code = "signed_request_missing"
    title = "The signed request is missing or unreadable"


class SignedRequestTooLargeError(PayloadTooLargeError):
    default_code = "signed_request_too_large"
    title = "The signed request is too large"


class SignedRequestInvalidError(UnauthorizedError):
    default_code = "signed_request_invalid"
    title = "The signed request could not be verified"


class DeletionRequestNotFoundError(NotFoundError):
    default_code = "deletion_request_not_found"
    title = "Deletion request not found"


class DisclosureRequiredError(ValidationAppError):
    default_code = "disclosure_required"
    title = "This target must disclose that the video was made with AI"
