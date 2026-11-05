from motionile.core.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError


class SnsMessageInvalidError(BadRequestError):
    default_code = "sns_message_invalid"
    title = "The SNS message is invalid"


class SnsSignatureInvalidError(ForbiddenError):
    default_code = "sns_signature_invalid"
    title = "The SNS signature is invalid"


class SnsTopicMismatchError(ForbiddenError):
    default_code = "sns_topic_mismatch"
    title = "The SNS topic is not the configured topic"


class SesNotificationsDisabledError(NotFoundError):
    default_code = "ses_notifications_disabled"
    title = "SES notifications are not configured"


class SuppressionNotFoundError(NotFoundError):
    default_code = "suppression_not_found"
    title = "Suppression not found"


class SuppressionExistsError(ConflictError):
    default_code = "suppression_exists"
    title = "The address is already suppressed"
