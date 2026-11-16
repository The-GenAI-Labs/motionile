from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from motionile.engine.studio import StudioOp, TimelineDocument
from motionile.mcp.models.common import (
    UNTRUSTED,
    IdempotencyKey,
    MaxCredits,
    PageInfo,
    PageInput,
    ToolInput,
    ToolOutput,
)

type ExportResolution = Literal["720p", "1080p"]
type Version = Annotated[int, Field(ge=1, le=2_147_483_647)]


class ListStudioProjectsInput(PageInput):
    pass


class StudioProjectSummary(ToolOutput):
    id: str
    name: str
    aspect: str
    duration_ms: int
    version: int
    updated_at: str
    web_url: str


class StudioProjectList(PageInfo):
    projects: list[StudioProjectSummary]


class GetStudioProjectInput(ToolInput):
    project_id: UUID = Field(description="The id of one of the user's Studio projects")


class StudioAssetItem(ToolOutput):
    id: str
    kind: str
    source: str
    status: str
    label: str
    duration_ms: int | None
    has_audio: bool
    transcript: str


class StudioExportItem(ToolOutput):
    id: str
    status: str
    progress: int
    resolution: str
    credits_reserved: int
    credits_charged: int | None
    video_url: str | None
    error_code: str | None
    created_at: str


class StudioProjectDetail(ToolOutput):
    id: str
    name: str
    aspect: str
    fps: int
    duration_ms: int
    version: int = Field(description="Pass as baseVersion to edit_studio_project")
    document: TimelineDocument
    assets: list[StudioAssetItem]
    exports: list[StudioExportItem]
    can_undo: bool
    can_redo: bool
    web_url: str


class EditStudioProjectInput(ToolInput):
    project_id: UUID = Field(description="The project to edit")
    base_version: Version = Field(description="The version returned by get_studio_project; stale versions are refused")
    ops: Annotated[list[StudioOp], Field(min_length=1, max_length=100)] = Field(
        description="Timeline operations applied in order as one revision, all or nothing"
    )
    summary: Annotated[str, StringConstraints(max_length=200), UNTRUSTED] = Field(
        default="", description="A short label for the version history"
    )


class EditStudioProjectResult(ToolOutput):
    revision_number: int
    version: int
    op_count: int
    summary: str
    project: StudioProjectDetail


class ExportStudioProjectInput(ToolInput):
    project_id: UUID = Field(description="The project to export")
    resolution: ExportResolution = Field(default="1080p", description="720p or 1080p on the shorter side")
    base_version: Version | None = Field(default=None, description="Refuse the export if the project moved on")
    max_credits: MaxCredits
    idempotency_key: IdempotencyKey


class StudioExportResult(ToolOutput):
    export_id: str
    project_id: str
    status: str
    resolution: str
    credits_reserved: int
    poll_after_seconds: int
    web_url: str
