from http import HTTPStatus

from motionile.core.errors import (
    AppError,
    ConflictError,
    FieldError,
    NotFoundError,
    PayloadTooLargeError,
    ServiceUnavailableError,
    ValidationAppError,
)
from motionile.modules.skills.validator import Finding


class SkillNotFoundError(NotFoundError):
    default_code = "skill_not_found"
    title = "Skill not found"


class SkillEmbeddingUnavailableError(AppError):
    status_code = HTTPStatus.BAD_GATEWAY
    default_code = "skill_embedding_unavailable"
    title = "The embedding provider is unavailable"


class SkillLibraryInvalidError(AppError):
    status_code = HTTPStatus.INTERNAL_SERVER_ERROR
    default_code = "skill_library_invalid"
    title = "The shipped skill library is invalid"


class SkillEmbeddingDimensionsError(AppError):
    status_code = HTTPStatus.INTERNAL_SERVER_ERROR
    default_code = "skill_embedding_dimensions"
    title = "The embedder does not match the embedding column"


class SkillInvalidError(ValidationAppError):
    default_code = "skill_invalid"
    title = "The skill is not valid"

    def __init__(self, errors: tuple[Finding, ...], warnings: tuple[Finding, ...] = ()) -> None:
        super().__init__(
            "The skill has problems that must be fixed before it can be saved.",
            errors=[FieldError(field=item.path or "skill", message=item.message, type=item.code) for item in errors],
        )
        self.findings = errors
        self.warning_findings = warnings


class SkillSlugTakenError(ConflictError):
    default_code = "skill_slug_taken"
    title = "You already have a skill with this name"


class SkillLimitReachedError(ConflictError):
    default_code = "skill_limit_reached"
    title = "You have reached the number of skills you can keep"


class SkillVersionNotFoundError(NotFoundError):
    default_code = "skill_version_not_found"
    title = "Skill version not found"


class SkillVersionNotPassedError(ConflictError):
    default_code = "skill_version_not_passed"
    title = "Only a version that passed the scan can be used"


class SkillNameImmutableError(ValidationAppError):
    default_code = "skill_name_immutable"
    title = "The name of a skill cannot change"


class SkillNotReadyError(ConflictError):
    default_code = "skill_not_ready"
    title = "The skill has no version that passed the scan yet"


class SkillVersionNotFlaggedError(ConflictError):
    default_code = "skill_version_not_flagged"
    title = "Only a flagged version can be overridden"


class SkillUploadTooLargeError(PayloadTooLargeError):
    default_code = "skill_upload_too_large"
    title = "The skill upload is too large"


class SkillVersionLimitReachedError(ConflictError):
    default_code = "skill_version_limit_reached"
    title = "This skill has reached the number of versions you can keep"


class SkillStorageLimitReachedError(ConflictError):
    default_code = "skill_storage_limit_reached"
    title = "You have reached the storage you can use for skills"


class SkillValidationTimeoutError(ValidationAppError):
    default_code = "skill_validation_timeout"
    title = "The skill took too long to validate"


class SkillValidationBusyError(ServiceUnavailableError):
    default_code = "skill_validation_busy"
    title = "Skill validation is busy, try again shortly"
