from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.engine.safety import ImageSubject, SafetyVerdict, SubjectType, TextSubject
from motionile.modules.safety.exceptions import raise_for_verdict
from motionile.modules.safety.factory import safety_service_for
from motionile.modules.safety.repository import SqlSafetyRepository
from motionile.modules.users import TextToScreen, UploadToScreen, content_screening, purge_registry

LEGAL_HOLD_NAME: Final = "safety_legal_hold"


async def screen_upload_or_raise(
    resources: Resources, subject: ImageSubject, data: bytes, media_type: str, *, is_image: bool
) -> SafetyVerdict:
    verdict = await safety_service_for(None, resources).screen_upload(subject, data, media_type, is_image=is_image)
    raise_for_verdict(verdict)
    return verdict


async def check_text_or_raise(resources: Resources, subject: TextSubject) -> SafetyVerdict:
    verdict = await safety_service_for(None, resources).check_text(subject)
    raise_for_verdict(verdict)
    return verdict


class SafetyScreener:
    async def screen_upload(self, resources: Resources, upload: UploadToScreen) -> None:
        subject = ImageSubject(upload.subject_type, upload.user_id, subject_id=upload.subject_id)
        await screen_upload_or_raise(resources, subject, upload.data, upload.media_type, is_image=upload.is_image)

    async def screen_text(self, resources: Resources, text: TextToScreen) -> None:
        subject = TextSubject(text.subject_type, text.text, text.user_id, subject_id=text.subject_id)
        await check_text_or_raise(resources, subject)


async def legal_hold_active(session: AsyncSession, user_id: UUID, now: datetime) -> bool:
    return await SqlSafetyRepository(session).has_legal_hold(user_id, now)


def register_screening() -> None:
    content_screening.register(SafetyScreener())
    purge_registry.register_hold(LEGAL_HOLD_NAME, legal_hold_active)


class SubjectTextScreen:
    def __init__(self, resources: Resources, subject_type: SubjectType) -> None:
        self._resources = resources
        self._subject_type = subject_type

    async def screen(self, user_id: UUID | None, text: str) -> bool:
        verdict = await safety_service_for(None, self._resources).check_text(
            TextSubject(self._subject_type, text, user_id)
        )
        if verdict.held:
            return True
        raise_for_verdict(verdict)
        return False
