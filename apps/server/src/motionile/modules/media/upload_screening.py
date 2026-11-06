from typing import Final
from uuid import UUID

from motionile.core.resources import Resources
from motionile.engine.safety import ImageSubject, SubjectType
from motionile.modules.safety import screen_upload_or_raise

UNTYPED_MEDIA: Final = "application/octet-stream"


async def screen_media_upload(resources: Resources, user_id: UUID, subject_type: SubjectType, data: bytes) -> None:
    subject = ImageSubject(subject_type, user_id)
    await screen_upload_or_raise(resources, subject, data, UNTYPED_MEDIA, is_image=False)
