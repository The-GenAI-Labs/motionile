from typing import Final
from uuid import UUID

from motionile.core.resources import Resources
from motionile.engine.safety import ImageSubject, SubjectType
from motionile.modules.safety import screen_upload_or_raise

UNTYPED_MEDIA: Final = "application/octet-stream"
FILE_SUBJECT: Final = SubjectType.RENDER_UPLOAD
IMAGE_SUBJECT: Final = SubjectType.SCENE_IMAGE


class SafetyRuntimeAssetScreen:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def screen_file(self, actor_id: UUID, data: bytes) -> None:
        subject = ImageSubject(FILE_SUBJECT, actor_id)
        await screen_upload_or_raise(self._resources, subject, data, UNTYPED_MEDIA, is_image=False)

    async def screen_image(self, actor_id: UUID, data: bytes, media_type: str) -> None:
        subject = ImageSubject(IMAGE_SUBJECT, actor_id)
        await screen_upload_or_raise(self._resources, subject, data, media_type, is_image=True)
