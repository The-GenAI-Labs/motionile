from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import Field, StringConstraints

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel
from motionile.engine.ai.ports import SkillLayer
from motionile.modules.skills.user_domain import (
    MAX_BODY_CHARACTERS,
    MAX_DESCRIPTION_LENGTH,
    MAX_FILE_BYTES,
    MAX_FILES,
    MAX_LICENSE_LENGTH,
    MAX_NAME_LENGTH,
    MAX_PATH_LENGTH,
    MAX_TOKENS_LENGTH,
    ScanStatus,
    SkillStatus,
)

MAX_REASON_LENGTH = 1000

type FileText = Annotated[str, StringConstraints(strip_whitespace=False, max_length=MAX_FILE_BYTES)]
type SkillBody = Annotated[
    str, StringConstraints(strip_whitespace=False, min_length=1, max_length=MAX_BODY_CHARACTERS * 2)
]
type FilePath = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, max_length=MAX_PATH_LENGTH)]


class DraftFile(StrictModel):
    path: FilePath
    content: FileText


class SkillDraft(StrictModel):
    name: str = Field(min_length=1, max_length=MAX_NAME_LENGTH)
    description: str = Field(min_length=1, max_length=MAX_DESCRIPTION_LENGTH)
    layer: SkillLayer
    license: str | None = Field(default=None, min_length=1, max_length=MAX_LICENSE_LENGTH)
    tokens: str | None = Field(default=None, min_length=1, max_length=MAX_TOKENS_LENGTH)
    format_base: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    body: SkillBody
    files: list[DraftFile] = Field(default_factory=list[DraftFile], max_length=MAX_FILES)
    keep_files: list[FilePath] = Field(default_factory=list[FilePath], max_length=MAX_FILES)


class RollbackRequest(StrictModel):
    version: int = Field(ge=1, le=100_000)


class OverrideRequest(StrictModel):
    reason: str = Field(min_length=1, max_length=MAX_REASON_LENGTH)


class SkillListQuery(PageQuery):
    layer: SkillLayer | None = None


class ExportQuery(StrictModel):
    version: int | None = Field(default=None, ge=1, le=100_000)


class FindingView(ResponseModel):
    code: str
    message: str
    path: str | None = None


class ValidationReportView(ResponseModel):
    valid: bool
    errors: list[FindingView]
    warnings: list[FindingView]
    name: str | None = None
    layer: SkillLayer | None = None
    file_count: int = 0


class ReasonView(ResponseModel):
    code: str
    source: str
    path: str | None = None


class FileView(ResponseModel):
    path: str
    content_type: str
    size_bytes: int
    sha256: str


class UserSkillVersionView(ResponseModel):
    version: int
    scan_status: ScanStatus
    layer: SkillLayer
    checksum: str
    created_at: datetime
    scanned_at: datetime | None
    activated_at: datetime | None
    is_current: bool
    overridden: bool
    reasons: list[ReasonView]
    scan_warnings: list[ReasonView]
    warnings: list[FindingView]


class UserSkillVersionDetailView(UserSkillVersionView):
    name: str
    description: str
    license: str | None
    tokens: str | None
    body: str
    files: list[FileView]
    override_reason: str | None
    format_base: str | None = Field(
        description="The built-in format slug a format skill extends; null for other layers"
    )


class UserSkillView(ResponseModel):
    id: UUID
    slug: str
    name: str
    description: str
    layer: SkillLayer
    enabled: bool
    status: SkillStatus
    current_version: int | None
    latest_version: int
    latest_scan_status: ScanStatus
    created_at: datetime
    updated_at: datetime


class UserSkillDetailView(UserSkillView):
    versions: list[UserSkillVersionView]


class SystemSkillView(ResponseModel):
    id: UUID
    slug: str
    name: str
    description: str
    layer: SkillLayer


class SkillListView(CursorPage[UserSkillView]):
    system: list[SystemSkillView]


class ImportResultView(ResponseModel):
    skill: UserSkillDetailView
    warnings: list[FindingView]


class UserSkillVersionPage(ResponseModel):
    items: list[UserSkillVersionView]


class FlaggedVersionView(ResponseModel):
    version_id: UUID
    skill_id: UUID
    owner_user_id: UUID
    slug: str
    version: int
    layer: SkillLayer
    created_at: datetime
    scanned_at: datetime | None
    reasons: list[ReasonView]
    body: str


class FlaggedPage(CursorPage[FlaggedVersionView]):
    pass


class OverrideView(ResponseModel):
    version_id: UUID
    skill_id: UUID
    version: int
    activated: bool
