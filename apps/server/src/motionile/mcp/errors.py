from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Final, Literal

from pydantic import ValidationError
from pydantic.alias_generators import to_camel

from motionile.core.errors import AppError

type ToolErrorCode = Literal[
    "insufficient_credits",
    "limit_exceeded",
    "not_found",
    "validation_failed",
    "refused",
    "rate_limited",
    "confirmation_required",
    "unavailable",
    "internal_error",
]
type DetailValue = str | int | bool | None

INSUFFICIENT_CREDIT_CODES: Final = frozenset({"insufficient_credits", "publication_insufficient_credits"})
LIMIT_CODES: Final = frozenset(
    {
        "max_credits_exceeded",
        "daily_limit_exceeded",
        "too_many_active_jobs",
        "daily_job_limit_reached",
        "daily_credit_limit_reached",
        "memory_limit_reached",
        "source_limit_reached",
        "account_limit_reached",
    }
)
REFUSAL_PREFIXES: Final = ("policy_", "input_refused", "account_limited", "generation_paused")
REFUSAL_CODES: Final = frozenset({"content_blocked", "content_held", "disclosure_required"})
MAX_FIELD_ERRORS: Final = 20
MAX_MESSAGE_CHARS: Final = 500


@dataclass(frozen=True)
class FieldProblem:
    field: str
    message: str
    code: str | None = None

    def content(self) -> dict[str, str]:
        body = {"field": self.field, "message": self.message[:MAX_MESSAGE_CHARS]}
        if self.code is not None:
            body["code"] = self.code
        return body


@dataclass(frozen=True)
class ToolFailure:
    code: ToolErrorCode
    message: str
    next_step: str | None = None
    reason: str | None = None
    field_errors: tuple[FieldProblem, ...] = ()
    details: Mapping[str, DetailValue] = field(default_factory=dict[str, DetailValue])

    def content(self, request_id: str | None) -> dict[str, object]:
        body: dict[str, object] = {"code": self.code, "message": self.message[:MAX_MESSAGE_CHARS]}
        if self.next_step is not None:
            body["nextStep"] = self.next_step
        if self.reason is not None:
            body["reason"] = self.reason
        if self.field_errors:
            body["errors"] = [problem.content() for problem in self.field_errors[:MAX_FIELD_ERRORS]]
        body.update({key: value for key, value in self.details.items() if value is not None and key not in body})
        if request_id is not None:
            body["requestId"] = request_id
        return body


class ToolFailed(Exception):  # noqa: N818
    def __init__(self, failure: ToolFailure) -> None:
        super().__init__(failure.code)
        self.failure = failure


class BearerRejectedError(Exception):
    pass


class DailyLimitReachedError(Exception):
    def __init__(self, remaining: int) -> None:
        super().__init__("daily credit limit reached")
        self.remaining = remaining


def field_path(location: Sequence[str | int]) -> str:
    return ".".join(str(part) if isinstance(part, int) else to_camel(part) for part in location)


def validation_failure(error: ValidationError, *, prefix: str = "arguments") -> ToolFailure:
    problems = tuple(
        FieldProblem(field=".".join(part for part in (prefix, field_path(item["loc"])) if part), message=item["msg"])
        for item in error.errors(include_url=False, include_input=False)
    )
    return ToolFailure(
        code="validation_failed",
        message="The arguments are invalid. Fix the listed fields and call the tool again.",
        field_errors=problems,
    )


def limit_failure(message: str, **details: DetailValue) -> ToolFailure:
    return ToolFailure(code="limit_exceeded", message=message, details=details)


STATUS_CODES: Final[dict[int, ToolErrorCode]] = {
    HTTPStatus.PAYMENT_REQUIRED: "insufficient_credits",
    HTTPStatus.NOT_FOUND: "not_found",
    HTTPStatus.BAD_REQUEST: "validation_failed",
    HTTPStatus.UNPROCESSABLE_CONTENT: "validation_failed",
    HTTPStatus.REQUEST_ENTITY_TOO_LARGE: "validation_failed",
    HTTPStatus.TOO_MANY_REQUESTS: "rate_limited",
    HTTPStatus.SERVICE_UNAVAILABLE: "unavailable",
}


def tool_code_for(error: AppError) -> ToolErrorCode:
    code = error.code
    if code in INSUFFICIENT_CREDIT_CODES:
        return "insufficient_credits"
    if code in LIMIT_CODES:
        return "limit_exceeded"
    if code in REFUSAL_CODES or code.startswith(REFUSAL_PREFIXES):
        return "refused"
    return STATUS_CODES.get(error.status_code, "refused")


def app_error_failure(error: AppError, *, billing_url: str) -> ToolFailure:
    code = tool_code_for(error)
    details: dict[str, DetailValue] = {to_camel(key): value for key, value in error.extensions.items()}
    retry_after = error.headers.get("Retry-After")
    if retry_after is not None and retry_after.isdigit():
        details["retryAfterSeconds"] = int(retry_after)
    return ToolFailure(
        code=code,
        message=error.detail or error.title,
        next_step=billing_url if code == "insufficient_credits" else None,
        reason=error.code,
        field_errors=tuple(
            FieldProblem(field=item.field, message=item.message, code=item.type) for item in error.errors
        ),
        details=details,
    )
