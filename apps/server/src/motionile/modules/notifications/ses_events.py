import re
from dataclasses import dataclass, field
from email.utils import parseaddr
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

type FeedbackKind = Literal["bounce", "complaint", "ignored"]

EMAIL_PATTERN: Final = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_EMAIL_LENGTH: Final = 320
MAX_RECIPIENTS: Final = 100
PERMANENT_BOUNCE: Final = "Permanent"


class Recipient(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    email_address: str = Field(alias="emailAddress", max_length=1024)


class BounceBody(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    bounce_type: str = Field(alias="bounceType", max_length=64)
    bounce_sub_type: str | None = Field(default=None, alias="bounceSubType", max_length=64)
    bounced_recipients: list[Recipient] = Field(alias="bouncedRecipients", max_length=MAX_RECIPIENTS)
    feedback_id: str | None = Field(default=None, alias="feedbackId", max_length=255)


class ComplaintBody(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    complained_recipients: list[Recipient] = Field(alias="complainedRecipients", max_length=MAX_RECIPIENTS)
    feedback_id: str | None = Field(default=None, alias="feedbackId", max_length=255)
    complaint_feedback_type: str | None = Field(default=None, alias="complaintFeedbackType", max_length=64)
    complaint_sub_type: str | None = Field(default=None, alias="complaintSubType", max_length=64)


class SesPayload(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    event_type: str | None = Field(default=None, alias="eventType", max_length=64)
    notification_type: str | None = Field(default=None, alias="notificationType", max_length=64)
    bounce: BounceBody | None = None
    complaint: ComplaintBody | None = None

    @property
    def kind(self) -> str | None:
        return self.event_type or self.notification_type


@dataclass(frozen=True, slots=True)
class SesFeedback:
    kind: FeedbackKind
    recipients: tuple[str, ...] = ()
    details: dict[str, Any] = field(default_factory=dict[str, Any])
    transient: int = 0


def clean_address(raw: str) -> str | None:
    _, address = parseaddr(raw)
    address = address.strip()
    if not address or len(address) > MAX_EMAIL_LENGTH or EMAIL_PATTERN.fullmatch(address) is None:
        return None
    return address


def addresses(recipients: list[Recipient]) -> tuple[str, ...]:
    cleaned = (clean_address(recipient.email_address) for recipient in recipients)
    return tuple(dict.fromkeys(address for address in cleaned if address is not None))


def bounce_feedback(bounce: BounceBody) -> SesFeedback:
    recipients = addresses(bounce.bounced_recipients)
    if bounce.bounce_type != PERMANENT_BOUNCE:
        return SesFeedback("ignored", transient=len(recipients))
    details: dict[str, Any] = {"bounceType": bounce.bounce_type}
    if bounce.bounce_sub_type:
        details["bounceSubType"] = bounce.bounce_sub_type
    if bounce.feedback_id:
        details["feedbackId"] = bounce.feedback_id
    return SesFeedback("bounce", recipients, details)


def complaint_feedback(complaint: ComplaintBody) -> SesFeedback:
    details: dict[str, Any] = {}
    if complaint.complaint_feedback_type:
        details["complaintFeedbackType"] = complaint.complaint_feedback_type
    if complaint.complaint_sub_type:
        details["complaintSubType"] = complaint.complaint_sub_type
    if complaint.feedback_id:
        details["feedbackId"] = complaint.feedback_id
    return SesFeedback("complaint", addresses(complaint.complained_recipients), details)


def parse_ses_feedback(message: str) -> SesFeedback:
    try:
        payload = SesPayload.model_validate_json(message)
    except ValidationError:
        return SesFeedback("ignored")
    if payload.kind == "Bounce" and payload.bounce is not None:
        return bounce_feedback(payload.bounce)
    if payload.kind == "Complaint" and payload.complaint is not None:
        return complaint_feedback(payload.complaint)
    return SesFeedback("ignored")
