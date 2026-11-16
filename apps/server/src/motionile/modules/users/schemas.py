from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel

type WebSearchDefault = Literal["auto", "on", "off"]
type ProfileNotice = Literal["email_suppressed", "consent_required"]
type LegalVersion = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$", max_length=40)]


class UserContactResponse(ResponseModel):
    id: UUID
    kind: Literal["email", "phone"]
    value: str
    verified: bool
    primary: bool
    deliverable: bool = Field(description="False when email to this address bounced or drew a complaint")


class UserProfileResponse(ResponseModel):
    id: UUID
    name: str | None
    status: str
    locale: str
    avatar_url: str | None
    contacts: list[UserContactResponse]
    created_at: datetime
    consent_required: bool = Field(description="True when the user must accept the current terms or privacy policy")
    notices: list[ProfileNotice] = Field(
        description="Account notices the web app shows: email_suppressed, consent_required"
    )


class UserProfileUpdateRequest(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    locale: str | None = Field(default=None, pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")

    @model_validator(mode="after")
    def has_update(self) -> "UserProfileUpdateRequest":
        if self.name is None and self.locale is None:
            raise ValueError("At least one profile field is required.")
        return self


class AvatarResponse(ResponseModel):
    url: str


class ContactAddRequest(StrictModel):
    identifier: str = Field(min_length=3, max_length=254)


class ContactChallengeResponse(ResponseModel):
    challenge_token: str
    destination: str
    channel: Literal["email", "whatsapp"]
    expires_in: int = 300
    resend_after: int = 60


class ContactVerifyRequest(StrictModel):
    challenge_token: str = Field(min_length=20, max_length=128)
    code: str = Field(pattern=r"^[0-9]{6}$")


class UserPreferencesResponse(ResponseModel):
    default_style: str | None
    pace: str
    language: str
    depth: str
    default_voice_id: UUID | None
    default_aspect: str
    captions_enabled: bool
    memory_enabled: bool
    web_search_default: WebSearchDefault


class UserPreferencesUpdateRequest(StrictModel):
    default_style: str | None = Field(default=None, max_length=80, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    pace: str = Field(max_length=32)
    language: str = Field(max_length=20)
    depth: str = Field(max_length=32)
    default_voice_id: UUID | None = None
    default_aspect: str = Field(max_length=10)
    captions_enabled: bool
    memory_enabled: bool | None = None
    web_search_default: WebSearchDefault | None = None


class OnboardingResponse(ResponseModel):
    tour_started: bool = Field(description="True once the guided first video started on any device")
    tour_dismissed: bool = Field(description="True once the user skipped or finished the guided first video")
    welcome_dismissed_for: UUID | None = Field(
        description="Credit ledger entry of the promotional grant whose banner the user dismissed last"
    )


class OnboardingUpdateRequest(StrictModel):
    tour_started: Literal[True] | None = Field(default=None, description="Mark the guided first video as started")
    tour_dismissed: Literal[True] | None = Field(default=None, description="Mark the guided first video as dismissed")
    welcome_dismissed_for: UUID | None = Field(
        default=None,
        description=(
            "Credit ledger entry of one of your own promotional grants from the last 30 days whose banner you "
            "dismissed; it only moves to a newer grant, and anything else is refused with welcome_entry_invalid"
        ),
    )

    @model_validator(mode="after")
    def has_update(self) -> "OnboardingUpdateRequest":
        if self.tour_started is None and self.tour_dismissed is None and self.welcome_dismissed_for is None:
            raise ValueError("At least one onboarding field is required.")
        return self


class ExportResponse(ResponseModel):
    status: Literal["queued"] = "queued"


class AccountDeletionConfirmRequest(ContactVerifyRequest):
    pass


class AdminUserQuery(PageQuery):
    search: str | None = Field(default=None, max_length=120)
    status: Literal["pending_verification", "active", "suspended", "deleted"] | None = None
    role: str | None = Field(default=None, max_length=40)
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort: Literal["created_desc", "created_asc"] = "created_desc"


class AdminUserSummary(ResponseModel):
    id: UUID
    name: str | None
    status: str
    primary_contact: str | None
    roles: list[str]
    created_at: datetime


class AdminUserListResponse(CursorPage[AdminUserSummary]):
    pass


class AdminUserAuditEntry(ResponseModel):
    id: UUID
    action: str
    actor_type: str
    target_type: str | None
    target_id: str | None
    created_at: datetime


class AdminUserDetailResponse(UserProfileResponse):
    roles: list[str]
    active_session_count: int
    mfa_enrolled: bool = Field(description="True when the user has a confirmed two-step verification factor")
    recent_audit: list[AdminUserAuditEntry]


class UserRoleMutationRequest(StrictModel):
    role_id: UUID


class ConsentAcceptRequest(StrictModel):
    terms_version: LegalVersion
    privacy_version: LegalVersion


class ConsentRecordView(ResponseModel):
    document: Literal["terms", "privacy"]
    version: str
    accepted_at: datetime
    context: Literal["registration", "oauth_registration", "reacceptance"]


class ConsentStatusResponse(ResponseModel):
    required: bool
    terms_version: str
    privacy_version: str
    accepted: list[ConsentRecordView] = Field(max_length=200)
