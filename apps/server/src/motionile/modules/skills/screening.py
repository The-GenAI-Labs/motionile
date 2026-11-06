from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol
from uuid import UUID

from motionile.core.resources import Resources
from motionile.engine.safety import UNAVAILABLE_REASON, ImageSubject, SubjectType, TextSubject
from motionile.modules.safety import safety_service_for, screen_upload_or_raise
from motionile.modules.skills.user_domain import FileKind
from motionile.modules.skills.validator import ValidatedFile

ARCHIVE_MEDIA_TYPE: Final = "application/zip"
RASTER_KINDS: Final = frozenset({FileKind.PNG, FileKind.JPEG, FileKind.WEBP})
REFUSED_REASON: Final = "safety_refused"

type TextOutcome = Literal["allowed", "refused", "unavailable"]


@dataclass(frozen=True, slots=True)
class SkillTextVerdict:
    outcome: TextOutcome
    reason_code: str | None = None


class SkillUploadScreen(Protocol):
    async def screen_archive(self, user_id: UUID, data: bytes) -> None: ...

    async def screen_images(self, user_id: UUID, files: Sequence[ValidatedFile]) -> None: ...


class SkillTextScreen(Protocol):
    async def check(self, user_id: UUID, version_id: UUID, text: str) -> SkillTextVerdict: ...


class SafetySkillScreen:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def screen_archive(self, user_id: UUID, data: bytes) -> None:
        subject = ImageSubject(SubjectType.SKILL_FILE, user_id)
        await screen_upload_or_raise(self._resources, subject, data, ARCHIVE_MEDIA_TYPE, is_image=False)

    async def screen_images(self, user_id: UUID, files: Sequence[ValidatedFile]) -> None:
        for item in files:
            if item.kind in RASTER_KINDS:
                subject = ImageSubject(SubjectType.SKILL_FILE, user_id)
                await screen_upload_or_raise(self._resources, subject, item.data, item.kind.content_type, is_image=True)

    async def check(self, user_id: UUID, version_id: UUID, text: str) -> SkillTextVerdict:
        subject = TextSubject(SubjectType.SKILL, text, user_id, subject_id=version_id)
        verdict = await safety_service_for(None, self._resources).check_text(subject)
        if verdict.allowed:
            return SkillTextVerdict("allowed")
        if verdict.reason_code == UNAVAILABLE_REASON:
            return SkillTextVerdict("unavailable")
        return SkillTextVerdict("refused", verdict.policy_code or verdict.reason_code or REFUSED_REASON)
