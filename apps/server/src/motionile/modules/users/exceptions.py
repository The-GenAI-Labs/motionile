from motionile.core.errors import PayloadTooLargeError


class AvatarTooLargeError(PayloadTooLargeError):
    default_code = "avatar_too_large"
    title = "The avatar image is too large"
