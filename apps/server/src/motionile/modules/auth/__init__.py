from motionile.modules.auth.dependencies import (
    CurrentPrincipalDep,
    MfaServiceDep,
    OAuthPrincipalDep,
    OptionalPrincipalDep,
    RequireRolesDep,
    enforce_csrf,
    identify_for_rate_limit,
    require_roles,
)
from motionile.modules.auth.events import SessionsRevokedEverywhere
from motionile.modules.auth.everyone import (
    EveryoneSignOut,
    InvalidOperatorError,
    LiveSessions,
    ReasonTooLongError,
    SignOutReport,
)
from motionile.modules.auth.exceptions import (
    MfaRequiredError,
    MfaResetForbiddenError,
    MfaSelfResetForbiddenError,
    VerificationRequiredError,
    mfa_required_response,
    verification_required_response,
)
from motionile.modules.auth.mfa_repository import mfa_enrolled
from motionile.modules.auth.mfa_service import MfaService
from motionile.modules.auth.models import Credential, MfaFactor, MfaRecoveryCode, OAuthIdentity, Session
from motionile.modules.auth.otp import OtpService
from motionile.modules.auth.purge import register_hooks
from motionile.modules.auth.router import auth_router
from motionile.modules.auth.runtime import AuthRuntime
from motionile.modules.auth.schemas import MfaResetRequest
from motionile.modules.auth.sessions import active_session_count, revoke_user_sessions, session_families

__all__ = [
    "AuthRuntime",
    "Credential",
    "CurrentPrincipalDep",
    "EveryoneSignOut",
    "FakeGrant",
    "FakeOAuthProvider",
    "InvalidOperatorError",
    "LiveSessions",
    "MfaFactor",
    "MfaRecoveryCode",
    "MfaRequiredError",
    "MfaResetForbiddenError",
    "MfaResetRequest",
    "MfaSelfResetForbiddenError",
    "MfaService",
    "MfaServiceDep",
    "OAuthIdentity",
    "OAuthPrincipalDep",
    "OptionalPrincipalDep",
    "OtpService",
    "ProviderIdentity",
    "ProviderName",
    "ReasonTooLongError",
    "RequireRolesDep",
    "Session",
    "SessionsRevokedEverywhere",
    "SignOutReport",
    "VerificationRequiredError",
    "active_session_count",
    "auth_router",
    "enforce_csrf",
    "identify_for_rate_limit",
    "mfa_enrolled",
    "mfa_required_response",
    "require_roles",
    "revoke_user_sessions",
    "session_families",
    "verification_required_response",
]

from motionile.modules.auth.oauth.fake import FakeGrant, FakeOAuthProvider
from motionile.modules.auth.oauth.providers import ProviderIdentity, ProviderName

register_hooks()
