from collections.abc import Sequence
from datetime import datetime
from http import HTTPStatus
from uuid import UUID

from motionile.core.errors import (
    AppError,
    ConflictError,
    FieldError,
    ForbiddenError,
    NotFoundError,
    RateLimitedError,
    ServiceUnavailableError,
    ValidationAppError,
)
from motionile.engine.ai.byom import SubmissionProblem
from motionile.engine.ai.formats import FieldIssue
from motionile.engine.ai.graphs.errors import LLM_FAILURE_MESSAGES
from motionile.engine.ai.guardrails import PolicyCode, policy_message
from motionile.engine.ai.llm.models import LlmErrorCode


class JobNotFoundError(NotFoundError):
    default_code = "job_not_found"
    title = "Job not found"


class AiUnavailableError(ServiceUnavailableError):
    default_code = LlmErrorCode.LLM_UNAVAILABLE.value
    title = "AI service unavailable"

    def __init__(self, error_code: LlmErrorCode) -> None:
        super().__init__(LLM_FAILURE_MESSAGES[error_code], code=error_code.value)


class TopicNotFoundError(NotFoundError):
    default_code = "topic_not_found"
    title = "Topic not found"


class TooManyActiveJobsError(ConflictError):
    default_code = "too_many_active_jobs"
    title = "Too many active jobs"

    def __init__(self, limit: int) -> None:
        super().__init__(
            "Wait for a running video to finish or cancel it before starting another.",
            extensions={"limit": limit},
        )


class JobInsufficientCreditsError(AppError):
    status_code = HTTPStatus.PAYMENT_REQUIRED
    default_code = "insufficient_credits"
    title = "Insufficient credits"

    def __init__(self, *, available: int, required: int) -> None:
        super().__init__(
            "The wallet does not hold enough available credits for this video.",
            extensions={"available": available, "required": required, "shortfall": max(0, required - available)},
        )


class StoryboardNotEditableError(ConflictError):
    default_code = "storyboard_not_editable"
    title = "Storyboard not editable"


class StoryboardNotFoundError(NotFoundError):
    default_code = "storyboard_not_found"
    title = "Storyboard not found"


class StoryboardVersionConflictError(ConflictError):
    default_code = "storyboard_version_conflict"
    title = "Storyboard version conflict"

    def __init__(self, current_version: int) -> None:
        super().__init__(
            "The storyboard changed since you loaded it. Reload it and apply your edit again.",
            extensions={"currentVersion": current_version},
        )


class StoryboardInvalidError(ValidationAppError):
    default_code = "storyboard_invalid"
    title = "Storyboard invalid"

    def __init__(self, errors: list[FieldError]) -> None:
        super().__init__("The storyboard has problems that must be fixed before it can be saved.", errors=errors)


class JobNotCancellableError(ConflictError):
    default_code = "job_not_cancellable"
    title = "Job cannot be cancelled"


class JobNotDeletableError(ConflictError):
    default_code = "job_not_deletable"
    title = "Job cannot be deleted"


class JobNotRevisableError(ConflictError):
    default_code = "job_not_revisable"
    title = "Job cannot be revised"


class InputRefusedError(ValidationAppError):
    default_code = "input_refused"
    title = "Request not supported"

    def __init__(self, policy: PolicyCode) -> None:
        super().__init__(policy_message(policy), extensions={"policy": policy.value})
        self.policy = policy


class StyleNotFoundError(ValidationAppError):
    default_code = "style_not_found"
    title = "Style not found"


class LanguageNotSupportedError(ValidationAppError):
    default_code = "language_not_supported"
    title = "Language not supported"


class AspectNotAllowedError(ValidationAppError):
    default_code = "aspect_not_allowed"
    title = "Aspect not allowed"


class JobOptionsInvalidError(ValidationAppError):
    default_code = "job_options_invalid"
    title = "Job options invalid"


class PipelineNotWiredError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("the pipeline runner is not wired")


class ShareNotFoundError(NotFoundError):
    default_code = "share_not_found"
    title = "Share link not found"


class ShareRenditionNotFoundError(NotFoundError):
    default_code = "share_rendition_not_found"
    title = "Rendition not found"


class JobNotShareableError(ConflictError):
    default_code = "job_not_shareable"
    title = "Job cannot be shared"


class PreviewNotShareableError(ConflictError):
    default_code = "preview_not_shareable"
    title = "Preview cannot be shared"


class PreviewVoiceNotAllowedError(ValidationAppError):
    default_code = "preview_voice_not_allowed"
    title = "Preview voice not allowed"


PIN_MESSAGES = {
    "pin_not_found": "One of the pinned skills does not exist.",
    "pin_disabled": "One of the pinned skills is disabled.",
    "pin_not_ready": "One of the pinned skills has no version that passed its checks yet.",
    "pin_duplicate": "A skill is pinned more than once.",
    "pin_system_style": "A built-in style is chosen with the style option, not by pinning.",
    "pin_system_format": "A built-in video type is chosen with the video type option, not by pinning.",
    "pin_style_limit": "Pin at most one style skill.",
    "pin_visual_limit": "Pin at most three visual skills.",
    "pin_domain_limit": "Pin at most two domain skills.",
    "pin_format_limit": "Pin at most one format skill.",
    "pin_format_conflict": "The pinned format skill does not match the chosen video type.",
    "pin_token_budget": "The pinned skills are too long to fit together.",
    "pin_style_conflict": "The chosen style differs from the pinned style skill.",
    "preview_needs_own_skill": "A preview needs one of your own skills.",
    "custom_style_required": "styleSkillId must be one of your own style skills, named by the storyboard's styleSkill.",
}
PIN_FALLBACK_MESSAGE = "The pinned skills cannot be used for this video."


class PinnedSkillsUnfitError(ValidationAppError):
    default_code = "pinned_skills_unfit"
    title = "Pinned skills do not fit"

    def __init__(self, reason: str, skill_id: UUID | None = None) -> None:
        extensions: dict[str, str] = {"reason": reason}
        if skill_id is not None:
            extensions["skillId"] = str(skill_id)
        super().__init__(PIN_MESSAGES.get(reason, PIN_FALLBACK_MESSAGE), extensions=extensions)
        self.reason = reason


class MaxCreditsExceededError(ValidationAppError):
    default_code = "max_credits_exceeded"
    title = "Estimate above the credit limit"

    def __init__(self, *, estimate: int, max_credits: int) -> None:
        super().__init__(
            "The estimate for this video is above the maximum you allowed, so nothing was reserved.",
            extensions={"estimate": estimate, "maxCredits": max_credits},
        )
        self.estimate = estimate
        self.max_credits = max_credits


class SubmissionInvalidError(ValidationAppError):
    default_code = "submission_invalid"
    title = "Submission invalid"

    def __init__(self, problems: Sequence[SubmissionProblem]) -> None:
        super().__init__(
            "The storyboard or the scene modules have problems that must be fixed before rendering.",
            errors=[FieldError(field=problem.path, message=problem.message, type=problem.code) for problem in problems],
            extensions={"problemCount": len(problems)},
        )
        self.problems = tuple(problems)


class FeedbackNotAllowedError(ConflictError):
    default_code = "feedback_not_allowed"
    title = "Feedback not allowed"


class FeedbackNotFoundError(NotFoundError):
    default_code = "feedback_not_found"
    title = "Feedback not found"


def retry_after_seconds(until: datetime, now: datetime) -> str:
    return str(max(1, int((until - now).total_seconds())))


class AccountLimitedError(ForbiddenError):
    default_code = "account_limited"
    title = "New videos are paused on this account"

    def __init__(self, limited_until: datetime) -> None:
        super().__init__(
            "New videos are paused on this account for a while because of unusual activity. Videos you already "
            "made stay available. Contact support if you think this is a mistake.",
            extensions={"limitedUntil": limited_until.isoformat()},
        )


class GenerationPausedError(ServiceUnavailableError):
    default_code = "generation_paused"
    title = "Video creation is paused"

    def __init__(self, resumes_at: datetime, now: datetime) -> None:
        super().__init__(
            "Motionile reached its capacity for today, so new videos are paused. Videos that are already running "
            "will finish. Try again after the time in resumesAt.",
            headers={"Retry-After": retry_after_seconds(resumes_at, now)},
            extensions={"resumesAt": resumes_at.isoformat()},
        )


class DailyJobLimitReachedError(RateLimitedError):
    default_code = "daily_job_limit_reached"
    title = "Daily video limit reached"

    def __init__(self, *, limit: int, resets_at: datetime, now: datetime) -> None:
        super().__init__(
            "You started the most videos allowed in one day. You can start more after the time in resetsAt.",
            headers={"Retry-After": retry_after_seconds(resets_at, now)},
            extensions={"limit": limit, "resetsAt": resets_at.isoformat()},
        )


class DailyCreditLimitReachedError(RateLimitedError):
    default_code = "daily_credit_limit_reached"
    title = "Daily credit limit reached"

    def __init__(self, *, limit: int, used: int, requested: int, resets_at: datetime, now: datetime) -> None:
        super().__init__(
            "This video would take you over the credits you can spend in one day. You can spend more after the "
            "time in resetsAt.",
            headers={"Retry-After": retry_after_seconds(resets_at, now)},
            extensions={
                "limit": limit,
                "used": used,
                "requested": requested,
                "remaining": max(0, limit - used),
                "resetsAt": resets_at.isoformat(),
            },
        )


class ShareBlockedError(ConflictError):
    default_code = "share_blocked"
    title = "Sharing is disabled for this video"

    def __init__(self) -> None:
        super().__init__(
            "A moderator disabled the public link of this video, so it cannot be shared again until the review "
            "is lifted. Contact support if you think this is a mistake."
        )


class FormatUnavailableError(ValidationAppError):
    default_code = "format_unavailable"
    title = "Video type unavailable"

    def __init__(self, video_type: str) -> None:
        super().__init__(
            "This video type is not available. Choose another type from the list of video types.",
            extensions={"videoType": video_type},
        )
        self.video_type = video_type


def field_error_of(issue: FieldIssue) -> FieldError:
    return FieldError(field=f"options.{issue.path or 'formatFields'}", message=issue.message, type=issue.code.value)


class FormatFieldsInvalidError(ValidationAppError):
    default_code = "format_fields_invalid"
    title = "Video type fields invalid"

    def __init__(self, issues: Sequence[FieldIssue]) -> None:
        super().__init__(
            "The fields for this video type are missing or do not fit it.",
            errors=[field_error_of(issue) for issue in issues],
            extensions={"problemCount": len(issues)},
        )
        self.issues = tuple(issues)


class FormatDurationNotAllowedError(ValidationAppError):
    default_code = "format_duration_not_allowed"
    title = "Duration not allowed for this video type"

    def __init__(self, *, video_type: str, minimum: int, maximum: int) -> None:
        super().__init__(
            f"A {video_type} video lasts between {minimum} and {maximum} seconds.",
            extensions={"videoType": video_type, "minSeconds": minimum, "maxSeconds": maximum},
        )
