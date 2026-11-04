from motionile.core.errors import ValidationAppError


class NotAnArticlePlatformError(ValidationAppError):
    default_code = "platform_not_article"
    title = "This platform does not publish articles"
