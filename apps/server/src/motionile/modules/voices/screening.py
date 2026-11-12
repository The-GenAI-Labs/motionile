from typing import Final
from uuid import UUID

from motionile.core.resources import Resources
from motionile.engine.safety import SubjectType
from motionile.modules.users import TextToScreen, UploadToScreen, content_screening

UNKNOWN_AUDIO_TYPE: Final = "application/octet-stream"


class RegistryAudioScreen:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def screen_audio(self, user_id: UUID, subject_type: SubjectType, data: bytes) -> None:
        await content_screening.screen_upload(
            self._resources, UploadToScreen(subject_type, user_id, data, UNKNOWN_AUDIO_TYPE, is_image=False)
        )

    async def screen_transcript(self, user_id: UUID, subject_type: SubjectType, text: str) -> None:
        await content_screening.screen_text(self._resources, TextToScreen(subject_type, user_id, text))
