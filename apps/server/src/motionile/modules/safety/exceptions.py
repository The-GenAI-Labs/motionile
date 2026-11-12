from typing import Final

from motionile.core.errors import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
    ValidationAppError,
)
from motionile.engine.ai.guardrails import PolicyCode, policy_message
from motionile.engine.safety import UNAVAILABLE_REASON, SafetyVerdict

MALWARE_REASON: Final = "upload_malware_detected"
IMAGE_UPLOADS_UNAVAILABLE_REASON: Final = "image_uploads_unavailable"
SCAN_TOO_LARGE_REASON: Final = "upload_too_large_to_scan"
UNDISCLOSED_REASONS: Final = frozenset({"child_safety_match", "child_safety_suspected"})


class ContentBlockedError(ValidationAppError):
    default_code = "content_blocked"
    title = "The content was refused by a safety check"


class ContentHeldError(ConflictError):
    default_code = "content_held"
    title = "The content is waiting for a safety review"


class SafetyUnavailableError(ServiceUnavailableError):
    default_code = "safety_unavailable"
    title = "A safety check is unavailable; try again shortly"


class MalwareDetectedError(ValidationAppError):
    default_code = MALWARE_REASON
    title = "The upload was refused by the malware scanner"


class UploadTooLargeToScanError(ValidationAppError):
    default_code = SCAN_TOO_LARGE_REASON
    title = "The upload is too large for the malware scanner"


class ImageUploadsUnavailableError(ServiceUnavailableError):
    default_code = IMAGE_UPLOADS_UNAVAILABLE_REASON
    title = "Image uploads are unavailable"


class SafetyReviewNotFoundError(NotFoundError):
    default_code = "safety_review_not_found"
    title = "Safety review not found"


class SafetyReviewResolvedError(ConflictError):
    default_code = "safety_review_already_resolved"
    title = "The safety review was already resolved differently"


class RestrictedReviewError(ForbiddenError):
    default_code = "safety_review_restricted"
    title = "This review is restricted to safety settings holders"


def blocked_error(verdict: SafetyVerdict) -> AppError:
    reason = verdict.reason_code or "content_blocked"
    if reason in UNDISCLOSED_REASONS:
        return ContentBlockedError()
    if verdict.policy_code is not None and verdict.policy_code in PolicyCode:
        policy = PolicyCode(verdict.policy_code)
        return ContentBlockedError(policy_message(policy), code=policy.value, extensions={"reason": reason})
    return ContentBlockedError(extensions={"reason": reason})


UPLOAD_ERRORS: Final[dict[str, type[AppError]]] = {
    MALWARE_REASON: MalwareDetectedError,
    SCAN_TOO_LARGE_REASON: UploadTooLargeToScanError,
    IMAGE_UPLOADS_UNAVAILABLE_REASON: ImageUploadsUnavailableError,
}


def verdict_error(verdict: SafetyVerdict) -> AppError | None:
    if verdict.allowed:
        return None
    reason = verdict.reason_code
    upload_error = UPLOAD_ERRORS.get(reason) if reason is not None else None
    if upload_error is not None:
        return upload_error()
    if verdict.held:
        return ContentHeldError(extensions={"reviewId": str(verdict.review_id)} if verdict.review_id else None)
    if reason == UNAVAILABLE_REASON:
        return SafetyUnavailableError()
    return blocked_error(verdict)


def raise_for_verdict(verdict: SafetyVerdict) -> None:
    error = verdict_error(verdict)
    if error is not None:
        raise error
