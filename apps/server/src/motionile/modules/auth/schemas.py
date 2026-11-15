import re
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BeforeValidator, Field, SecretStr, model_validator

from motionile.core.schemas import ResponseModel, StrictModel


def exact_secret(value: object) -> object:
    return SecretStr(value) if isinstance(value, str) else value


Password = Annotated[SecretStr, BeforeValidator(exact_secret), Field(min_length=10, max_length=128)]
SubmittedPassword = Annotated[SecretStr, BeforeValidator(exact_secret), Field(min_length=1, max_length=128)]
LegalVersion = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$", max_length=40)]
Code = Annotated[str, Field(pattern=r"^[0-9]{6}$")]


class RegisterRequest(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    email: str | None = Field(default=None, min_length=3, max_length=254)
    phone: str | None = Field(default=None, min_length=7, max_length=32)
    password: Password
    accepted_terms_version: LegalVersion = Field(description="The terms of service version the user accepted")
    accepted_privacy_version: LegalVersion = Field(description="The privacy policy version the user accepted")

    @model_validator(mode="after")
    def exactly_one_contact(self) -> Self:
        if (self.email is None) == (self.phone is None):
            raise ValueError("Supply exactly one email or phone number.")
        return self


class IdentifierRequest(StrictModel):
    identifier: str = Field(min_length=3, max_length=254)


class LoginRequest(IdentifierRequest):
    password: SubmittedPassword


class CodeRequest(StrictModel):
    code: Code


class ResetPasswordRequest(CodeRequest):
    new_password: Password


class ChangePasswordRequest(StrictModel):
    current_password: SubmittedPassword
    new_password: Password


class ChallengeResponse(ResponseModel):
    destination: str
    channel: Literal["email", "whatsapp"]
    expires_in: int = 300
    resend_after: int = 60


class ContactResponse(ResponseModel):
    kind: str
    destination: str
    verified: bool
    primary: bool


class SessionUser(ResponseModel):
    id: UUID
    name: str | None
    status: str
    roles: list[str]
    permissions: list[str]
    contacts: list[ContactResponse]
    has_password: bool
    linked_providers: list[str]
    consent_required: bool = Field(description="True when the user must accept the current terms or privacy policy")


class SessionResponse(ResponseModel):
    id: UUID
    device_label: str | None
    ip: str | None
    created_at: datetime
    last_used_at: datetime
    current: bool


class SessionsResponse(ResponseModel):
    items: list[SessionResponse]
    next_cursor: str | None = None


class JwksResponse(ResponseModel):
    keys: list[dict[str, str]]


class OAuthStartQuery(StrictModel):
    next: str = Field(default="/dashboard", max_length=1024)
    intent: Literal["login", "link"] = "login"
    accepted_terms_version: LegalVersion | None = Field(
        default=None, description="The terms version shown on the sign-up page; recorded when an account is created"
    )
    accepted_privacy_version: LegalVersion | None = Field(
        default=None, description="The privacy version shown on the sign-up page; recorded when an account is created"
    )


class OAuthStartResponse(ResponseModel):
    url: str


class OAuthCallbackQuery(StrictModel):
    state: str = Field(default="", max_length=256)
    code: str = Field(default="", max_length=2048)
    error: str | None = Field(default=None, max_length=128)
    error_description: str | None = Field(default=None, max_length=1024, validation_alias="error_description")
    error_uri: str | None = Field(default=None, max_length=2048, validation_alias="error_uri")
    scope: str | None = Field(default=None, max_length=2048)
    authuser: str | None = Field(default=None, max_length=32)
    prompt: str | None = Field(default=None, max_length=128)
    session_state: str | None = Field(default=None, max_length=256, validation_alias="session_state")


class SessionListQuery(StrictModel):
    cursor: str | None = Field(default=None, max_length=512)
    limit: int = Field(default=20, ge=1, le=100)


MfaMethod = Literal["totp", "recovery"]
TotpCode = Annotated[str, Field(pattern=r"^[0-9]{6}$", repr=False)]
MfaCode = Annotated[
    str,
    Field(
        min_length=6,
        max_length=16,
        pattern=r"^[0-9A-Za-z -]+$",
        repr=False,
        description="A six-digit authenticator code, or a recovery code such as abcd-efgh-jk",
    ),
]


class MfaVerifyRequest(StrictModel):
    code: MfaCode
    method: MfaMethod = "totp"


class MfaDisableRequest(MfaVerifyRequest):
    pass


class TotpCodeRequest(StrictModel):
    code: TotpCode


class MfaResetRequest(StrictModel):
    reason: str = Field(min_length=1, max_length=500, description="Why the factor is reset; recorded in the audit log")


class MfaChallengeResponse(ResponseModel):
    methods: list[MfaMethod] = Field(default_factory=lambda: ["totp", "recovery"])
    expires_in: int = 300


class MfaStatusResponse(ResponseModel):
    enrolled: bool
    required: bool = Field(description="True when a role of the user makes multi-factor authentication mandatory")
    recovery_codes_remaining: int
    confirmed_at: datetime | None


class TotpSetupResponse(ResponseModel):
    secret: str = Field(repr=False, description="Base32 secret without padding. It is shown only in this response.")
    otpauth_uri: str = Field(repr=False, description="otpauth:// provisioning URI for authenticator apps")


class RecoveryCodesResponse(ResponseModel):
    recovery_codes: list[str] = Field(repr=False, description="Ten single-use codes. They are shown only once.")


ReauthenticationMethod = Literal["password", "totp", "recovery", "otp"]
SIX_DIGITS = re.compile(r"^[0-9]{6}$")


class ReauthenticateRequest(StrictModel):
    method: ReauthenticationMethod = Field(
        description="With two-step verification on, totp with an authenticator code or recovery with a recovery "
        "code; otherwise password with the current password or otp with the code sent by "
        "POST /v1/auth/reauthentication/code"
    )
    password: SubmittedPassword | None = None
    code: str | None = Field(
        default=None,
        min_length=6,
        max_length=16,
        pattern=r"^[0-9A-Za-z -]+$",
        repr=False,
        description="A six-digit authenticator or emailed code, or a recovery code such as abcd-efgh-jk",
    )

    @model_validator(mode="after")
    def proof_matches_method(self) -> Self:
        if (self.method == "password") != (self.password is not None):
            raise ValueError("Send the password with the password method and only with it.")
        if (self.method != "password") != (self.code is not None):
            raise ValueError("Send a code with the totp, recovery and otp methods and only with them.")
        if self.method in {"totp", "otp"} and (self.code is None or SIX_DIGITS.fullmatch(self.code) is None):
            raise ValueError("Send a six-digit code with the totp and otp methods.")
        return self


class ReauthenticationStatusResponse(ResponseModel):
    methods: list[ReauthenticationMethod] = Field(description="The ways this user can confirm it is them")
    otp_destination: str | None = Field(description="Masked primary contact that receives the otp code")
    authenticated_at: datetime | None = Field(description="When this session last confirmed it is the user")
    expires_at: datetime | None = Field(description="Until when that confirmation allows sensitive changes")
    max_age_seconds: int = Field(description="How long a confirmation lasts")


class ReauthenticationResponse(ResponseModel):
    authenticated_at: datetime
    expires_at: datetime
