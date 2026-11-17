from http import HTTPStatus
from typing import Final

from motionile.core.errors import (
    AppError,
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    ServiceUnavailableError,
    ValidationAppError,
)
from motionile.engine.studio import StudioErrorCode, StudioOpError

CONFLICT_CODES: Final = frozenset(
    {StudioErrorCode.TRACK_LOCKED, StudioErrorCode.TRANSCRIPT_UNAVAILABLE, StudioErrorCode.ASSET_NOT_FOUND}
)


class StudioProjectNotFoundError(NotFoundError):
    default_code = "studio_project_not_found"
    title = "Studio project not found"


class StudioAssetNotFoundError(NotFoundError):
    default_code = "studio_asset_not_found"
    title = "Studio media not found"


class StudioExportNotFoundError(NotFoundError):
    default_code = "studio_export_not_found"
    title = "Studio export not found"


class StudioRevisionNotFoundError(NotFoundError):
    default_code = "studio_revision_not_found"
    title = "Studio revision not found"


class StudioJobNotFoundError(NotFoundError):
    default_code = "studio_job_not_found"
    title = "That video does not exist"


class StudioVersionConflictError(ConflictError):
    default_code = "studio_version_conflict"
    title = "The project changed since you loaded it"

    def __init__(self, current_version: int) -> None:
        super().__init__(
            "Another edit was saved first. Reload the project and apply your change again.",
            extensions={"currentVersion": current_version},
        )


class StudioDisabledError(ServiceUnavailableError):
    default_code = "studio_unavailable"
    title = "Motionile Studio is not available right now"


class StudioAgentDisabledError(ServiceUnavailableError):
    default_code = "studio_agent_unavailable"
    title = "The Studio agent is not available right now"


class StudioProjectLimitError(ConflictError):
    default_code = "studio_project_limit_reached"
    title = "Studio project limit reached"


class StudioAssetLimitError(ConflictError):
    default_code = "studio_asset_limit_reached"
    title = "Studio media limit reached"


class StudioDailyAssetLimitError(ConflictError):
    default_code = "studio_daily_asset_limit_reached"
    title = "You added the most media allowed today"


class StudioNothingToUndoError(ConflictError):
    default_code = "studio_nothing_to_undo"
    title = "There is nothing to undo"


class StudioNothingToRedoError(ConflictError):
    default_code = "studio_nothing_to_redo"
    title = "There is nothing to redo"


class StudioRestoreUnavailableError(ConflictError):
    default_code = "studio_restore_unavailable"
    title = "That version can no longer be restored"


class StudioAssetInUseError(ConflictError):
    default_code = "studio_asset_in_use"
    title = "The media is used on the timeline"


class StudioAssetNotReadyError(ConflictError):
    default_code = "studio_asset_not_ready"
    title = "The media is still being prepared"


class StudioJobNotImportableError(ConflictError):
    default_code = "studio_job_not_importable"
    title = "That video cannot be imported"


class StudioProjectEmptyError(ValidationAppError):
    default_code = "studio_project_empty"
    title = "The timeline is empty"


class StudioExportInProgressError(ConflictError):
    default_code = "studio_export_in_progress"
    title = "An export of this project is already running"


class StudioMaxCreditsExceededError(ConflictError):
    default_code = "max_credits_exceeded"
    title = "The export costs more than allowed"


class StudioExportNotCancellableError(ConflictError):
    default_code = "studio_export_not_cancellable"
    title = "The export has already finished"


class StudioUploadTooLargeError(PayloadTooLargeError):
    default_code = "studio_upload_too_large"
    title = "The upload is too large"


class StudioUploadRejectedError(ValidationAppError):
    default_code = "studio_upload_rejected"
    title = "The upload cannot be used"


class StudioOperationError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_CONTENT
    default_code = "studio_op_invalid"
    title = "The edit cannot be applied"


def operation_problem(error: StudioOpError) -> AppError:
    extensions: dict[str, str | int | bool] = {}
    if error.op_index is not None:
        extensions["opIndex"] = error.op_index
    if error.code in CONFLICT_CODES:
        return ConflictError(error.message, code=error.code.value, extensions=extensions)
    return StudioOperationError(error.message, code=error.code.value, extensions=extensions)
