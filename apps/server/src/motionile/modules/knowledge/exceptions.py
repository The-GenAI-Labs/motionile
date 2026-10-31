from motionile.core.errors import ConflictError, NotFoundError, PayloadTooLargeError, ValidationAppError


class SourceNotFoundError(NotFoundError):
    default_code = "knowledge_source_not_found"
    title = "Source not found"


class SourceExistsError(ConflictError):
    default_code = "knowledge_source_exists"
    title = "The source is already in your library"


class SourceLimitReachedError(ConflictError):
    default_code = "knowledge_source_limit_reached"
    title = "Source limit reached"


class SourceBusyError(ConflictError):
    default_code = "knowledge_source_busy"
    title = "The source is still being processed"


class SourceNotRefreshableError(ConflictError):
    default_code = "knowledge_source_not_refreshable"
    title = "Only web page sources can be refreshed"


class SourceNotReadyError(ConflictError):
    default_code = "knowledge_source_not_ready"
    title = "The source is not ready"


class UrlNotAllowedError(ValidationAppError):
    default_code = "knowledge_url_not_allowed"
    title = "This address cannot be added"


class UploadTooLargeError(PayloadTooLargeError):
    default_code = "knowledge_upload_too_large"
    title = "The document is too large"


class UploadUnsupportedError(ValidationAppError):
    default_code = "knowledge_upload_unsupported"
    title = "Unsupported document"
