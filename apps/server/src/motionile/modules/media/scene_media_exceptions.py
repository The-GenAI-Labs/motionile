from http import HTTPStatus

from motionile.core.errors import AppError, NotFoundError, PayloadTooLargeError, ServiceUnavailableError


class MediaUnavailableError(ServiceUnavailableError):
    default_code = "media_unavailable"
    title = "Scene media is not available right now"


class RightsAttestationRequiredError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_CONTENT
    default_code = "rights_attestation_required"
    title = "Confirm that you have the rights to use this image"


class SceneUploadInvalidError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_CONTENT
    default_code = "scene_upload_invalid"
    title = "The image must be a PNG, JPEG or WebP file"


class SceneUploadTooLargeError(PayloadTooLargeError):
    default_code = "scene_upload_too_large"
    title = "The image is too large"


class StockItemNotFoundError(NotFoundError):
    default_code = "stock_item_not_found"
    title = "That stock item is not available"


class StockSearchUnavailableError(ServiceUnavailableError):
    default_code = "stock_unavailable"
    title = "Stock search is not available right now"


class JobMediaNotFoundError(NotFoundError):
    default_code = "job_not_found"
    title = "Job not found"
