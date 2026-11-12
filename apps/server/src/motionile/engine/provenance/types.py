import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

PLATFORM_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
FIELD_PATTERN: Final = re.compile(r"^[A-Za-z][A-Za-z0-9_.]{0,63}$")


class AiDisclosure(StrEnum):
    AI_ASSISTED = "ai_assisted"
    REALISTIC_SYNTHETIC = "realistic_synthetic"


class DisclosureMethod(StrEnum):
    PLATFORM_FIELD = "platform_field"
    CAPTION_LINE = "caption_line"
    ARTICLE_LINE = "article_line"
    CONTENT_CREDENTIALS = "content_credentials"
    CREATOR_IN_APP = "creator_in_app"


@dataclass(frozen=True, slots=True)
class DisclosureInputs:
    photographic_generated_images: int
    generated_clips: int
    cloned_voice: bool

    def __post_init__(self) -> None:
        if self.photographic_generated_images < 0 or self.generated_clips < 0:
            raise ValueError("disclosure counts must not be negative")


@dataclass(frozen=True, slots=True)
class PlatformDisclosure:
    platform: str
    field: str | None
    value: bool
    required: bool
    locked: bool
    method: DisclosureMethod

    def __post_init__(self) -> None:
        if PLATFORM_PATTERN.fullmatch(self.platform) is None:
            raise ValueError("platform must be a platform key such as youtube")
        if self.field is not None and FIELD_PATTERN.fullmatch(self.field) is None:
            raise ValueError("field must be the platform's field name such as status.containsSyntheticMedia")
        if (self.method is DisclosureMethod.PLATFORM_FIELD) != (self.field is not None):
            raise ValueError("a platform field is named exactly when the disclosure is applied through it")
        if self.locked != self.required:
            raise ValueError("a disclosure is locked exactly when it is required")
        if self.required and not self.value:
            raise ValueError("a required disclosure is always applied")
