from fastapi import Request
from fastapi.responses import JSONResponse

from motionile.core.errors import ConflictError, ForbiddenError, ProblemDetails, problem_response, request_id_of
from motionile.core.security.cookies import CookieManager
from motionile.modules.auth.schemas import ChallengeResponse, MfaChallengeResponse


class VerificationProblem(ProblemDetails):
    challenge: ChallengeResponse


class VerificationRequiredError(ForbiddenError):
    default_code = "verification_required"
    title = "Contact verification required"

    def __init__(self, ticket: str, challenge: ChallengeResponse) -> None:
        super().__init__()
        self.ticket = ticket
        self.challenge = challenge


async def verification_required_response(request: Request, error: Exception) -> JSONResponse:
    if not isinstance(error, VerificationRequiredError):
        raise TypeError("Expected a verification-required error")
    response = problem_response(
        VerificationProblem(
            status=403,
            code=error.code,
            title=error.title,
            instance=request.url.path,
            request_id=request_id_of(request),
            challenge=error.challenge,
        )
    )
    CookieManager.for_settings(request.app.state.resources.settings).set_ticket(response, error.ticket)
    return response


class MfaSelfResetForbiddenError(ConflictError):
    default_code = "mfa_self_reset_forbidden"
    title = "You cannot reset your own multi-factor authentication"


class MfaResetForbiddenError(ForbiddenError):
    default_code = "mfa_reset_forbidden"
    title = "You cannot reset the multi-factor authentication of a user with more access than you"


class MfaProblem(ProblemDetails):
    mfa: MfaChallengeResponse


class MfaRequiredError(ForbiddenError):
    default_code = "mfa_required"
    title = "Multi-factor authentication required"

    def __init__(self, ticket: str) -> None:
        super().__init__()
        self.ticket = ticket


async def mfa_required_response(request: Request, error: Exception) -> JSONResponse:
    if not isinstance(error, MfaRequiredError):
        raise TypeError("Expected an MFA-required error")
    response = problem_response(
        MfaProblem(
            status=403,
            code=error.code,
            title=error.title,
            instance=request.url.path,
            request_id=request_id_of(request),
            mfa=MfaChallengeResponse(),
        )
    )
    CookieManager.for_settings(request.app.state.resources.settings).set_mfa_ticket(response, error.ticket)
    return response
