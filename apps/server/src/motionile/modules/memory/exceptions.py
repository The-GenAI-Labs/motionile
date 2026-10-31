from motionile.core.errors import ConflictError, NotFoundError, ValidationAppError


class MemoryNotFoundError(NotFoundError):
    default_code = "memory_not_found"
    title = "Memory not found"


class MemoryLimitReachedError(ConflictError):
    default_code = "memory_limit_reached"
    title = "Memory limit reached"


class MemoryDuplicateError(ConflictError):
    default_code = "memory_duplicate"
    title = "The memory already exists"


class MemoryNotProposedError(ConflictError):
    default_code = "memory_not_proposed"
    title = "The memory is not waiting for a decision"


class MemoryNotEditableError(ConflictError):
    default_code = "memory_not_editable"
    title = "The memory can no longer be edited"


class MemoryContentTooLongError(ValidationAppError):
    default_code = "memory_content_too_long"
    title = "The memory is too long"


class MemoryContentRejectedError(ValidationAppError):
    default_code = "memory_content_rejected"
    title = "The memory cannot be stored"
