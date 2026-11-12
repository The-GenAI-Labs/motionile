from typing import ClassVar
from uuid import UUID

from motionile.core.events import DomainEvent


class SafetyReviewOpened(DomainEvent):
    name: ClassVar[str] = "safety.review_opened"
    review_id: UUID
    subject_type: str
    subject_id: UUID | None
    job_id: UUID | None
    user_id: UUID | None


class SafetyReviewResolved(DomainEvent):
    name: ClassVar[str] = "safety.review_resolved"
    review_id: UUID
    subject_type: str
    subject_id: UUID | None
    job_id: UUID | None
    approved: bool


class ChildSafetyMatched(DomainEvent):
    name: ClassVar[str] = "safety.child_safety_match"
    user_id: UUID | None
    review_id: UUID
