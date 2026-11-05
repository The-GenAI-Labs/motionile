from datetime import timedelta
from enum import StrEnum
from typing import Final, Literal

type UserReportReason = Literal[
    "sexual_content",
    "violence",
    "hate_or_harassment",
    "misinformation",
    "copyright",
    "privacy",
    "spam_or_scam",
    "voice_misuse",
    "other",
]
type ReportReason = UserReportReason | Literal["job_velocity"]
type ReportStatus = Literal["open", "actioned", "dismissed"]
type ReportAction = Literal["share_link_disabled", "owner_suspended", "voice_disabled", "limits_applied"]
type SubjectType = Literal["share_link", "voice", "account"]

VELOCITY_REASON: Final = "job_velocity"
SYSTEM_SOURCE: Final = "system"
USER_SOURCE: Final = "user"
VELOCITY_SOURCE: Final = "velocity_detector"
MODERATOR_SOURCE: Final = "moderator"
VELOCITY_WINDOW: Final = timedelta(hours=1)
VELOCITY_REPORT_COOLDOWN: Final = timedelta(days=1)
VELOCITY_BATCH: Final = 200
DUPLICATE_WINDOW: Final = timedelta(days=1)

REASON_LABELS: Final[dict[str, str]] = {
    "sexual_content": "Sexual content",
    "violence": "Violence or graphic content",
    "hate_or_harassment": "Hate or harassment",
    "misinformation": "Misinformation",
    "copyright": "Copyright infringement",
    "privacy": "Privacy violation",
    "spam_or_scam": "Spam or scam",
    "voice_misuse": "Misuse of a person's voice",
    "job_velocity": "Unusual volume of new videos",
    "other": "Policy violation",
}


class ModerationAction(StrEnum):
    DISABLE_SHARE_LINK = "share_link_disabled"
    SUSPEND_OWNER = "owner_suspended"
    APPLY_LIMITS = "limits_applied"


def reason_label(reason: str) -> str:
    return REASON_LABELS.get(reason, REASON_LABELS["other"])
