from motionile.core.errors import PayloadTooLargeError, ValidationAppError


class AvatarTooLargeError(PayloadTooLargeError):
    default_code = "avatar_too_large"
    title = "The avatar image is too large"


class WelcomeEntryInvalidError(ValidationAppError):
    default_code = "welcome_entry_invalid"
    title = "The entry is not a newer recent credit grant of yours"
