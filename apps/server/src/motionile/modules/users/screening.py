from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID

from motionile.core.errors import ServiceUnavailableError
from motionile.core.resources import Resources
from motionile.engine.safety import SubjectType


class ScreeningUnavailableError(ServiceUnavailableError):
    default_code = "safety_unavailable"
    title = "Safety checks unavailable"


@dataclass(frozen=True, slots=True)
class UploadToScreen:
    subject_type: SubjectType
    user_id: UUID
    data: bytes = field(repr=False)
    media_type: str
    is_image: bool
    subject_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class TextToScreen:
    subject_type: SubjectType
    user_id: UUID | None
    text: str = field(repr=False)
    subject_id: UUID | None = None


class ContentScreener(Protocol):
    async def screen_upload(self, resources: Resources, upload: UploadToScreen) -> None: ...

    async def screen_text(self, resources: Resources, text: TextToScreen) -> None: ...


class ContentScreening:
    def __init__(self) -> None:
        self._screener: ContentScreener | None = None

    @property
    def registered(self) -> bool:
        return self._screener is not None

    def register(self, screener: ContentScreener) -> None:
        if self._screener is not None:
            raise ValueError("a content screener is already registered")
        self._screener = screener

    def _require(self) -> ContentScreener:
        if self._screener is None:
            raise ScreeningUnavailableError
        return self._screener

    async def screen_upload(self, resources: Resources, upload: UploadToScreen) -> None:
        await self._require().screen_upload(resources, upload)

    async def screen_text(self, resources: Resources, text: TextToScreen) -> None:
        await self._require().screen_text(resources, text)


content_screening = ContentScreening()
