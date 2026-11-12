import re
from datetime import datetime
from typing import Annotated, Any, Final
from uuid import UUID

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel
from motionile.modules.runtime_assets.domain import (
    MAX_TAGS,
    SLUG_MAX_LENGTH,
    SLUG_PATTERN,
    TAG_MAX_LENGTH,
    TAG_PATTERN,
    RuntimeAssetKind,
)

HTTPS_URL_PATTERN: Final = re.compile(r"^https://\S+$")
MAX_URL_LENGTH: Final = 2000


def require_https_url(value: str) -> str:
    if HTTPS_URL_PATTERN.fullmatch(value) is None:
        raise ValueError("must be an https URL without whitespace")
    return value


def unique_tags(values: list[str]) -> list[str]:
    if len(set(values)) != len(values):
        raise ValueError("tags must be unique")
    return values


type RuntimeAssetSlug = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=SLUG_PATTERN, max_length=SLUG_MAX_LENGTH)
]
type RuntimeAssetTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
type RuntimeAssetDescription = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
type RuntimeAssetTag = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=TAG_PATTERN, max_length=TAG_MAX_LENGTH)
]
type RuntimeAssetTags = Annotated[list[RuntimeAssetTag], Field(max_length=MAX_TAGS), AfterValidator(unique_tags)]
type RuntimeAssetLicence = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
type RuntimeAssetAuthor = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
type RuntimeAssetUrl = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=9, max_length=MAX_URL_LENGTH),
    AfterValidator(require_https_url),
]


class RuntimeAssetFields(StrictModel):
    kind: RuntimeAssetKind
    slug: RuntimeAssetSlug
    title: RuntimeAssetTitle
    description: RuntimeAssetDescription
    tags: RuntimeAssetTags = Field(default_factory=list[str])
    licence: RuntimeAssetLicence
    licence_url: RuntimeAssetUrl
    source_url: RuntimeAssetUrl
    author: RuntimeAssetAuthor
    attribution_required: bool = False


class RuntimeAssetView(ResponseModel):
    id: UUID
    kind: RuntimeAssetKind
    slug: str
    title: str
    description: str
    tags: list[str]
    content_type: str
    size_bytes: int
    sha256: str = Field(description="Lowercase hexadecimal SHA-256 of the stored file")
    licence: str
    licence_url: str
    source_url: str
    author: str
    attribution_required: bool
    enabled: bool
    preview_url: str | None = None
    download_url: str
    metadata: dict[str, Any]
    created_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class RuntimeAssetPage(CursorPage[RuntimeAssetView]):
    pass


class RuntimeAssetListQuery(PageQuery):
    kind: RuntimeAssetKind | None = None
    enabled: bool | None = None


class RuntimeAssetUpdateRequest(StrictModel):
    title: RuntimeAssetTitle | None = None
    description: RuntimeAssetDescription | None = None
    tags: RuntimeAssetTags | None = None
    licence: RuntimeAssetLicence | None = None
    licence_url: RuntimeAssetUrl | None = None
    source_url: RuntimeAssetUrl | None = None
    author: RuntimeAssetAuthor | None = None
    attribution_required: bool | None = None

    @model_validator(mode="after")
    def require_a_change(self) -> "RuntimeAssetUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        cleared = sorted(name for name in self.model_fields_set if getattr(self, name) is None)
        if cleared:
            raise ValueError(f"{', '.join(cleared)} cannot be cleared")
        return self
