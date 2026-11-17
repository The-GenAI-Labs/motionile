from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from motionile.core.schemas import CursorPage, ResponseModel, StrictModel
from motionile.engine.ai.studio import MAX_MESSAGE_CHARS
from motionile.engine.studio import AspectName, StoredOp, StudioOp, TimelineDocument, TimelineFps
from motionile.modules.studio.domain import (
    AssetSource,
    AssetStatus,
    ExportResolution,
    ExportStatus,
    RevisionAuthor,
    RevisionKind,
    TranscriptStatus,
)

type ProjectName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
type Version = Annotated[int, Field(ge=1, le=2_147_483_647)]
type Summary = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class ProjectCreateRequest(StrictModel):
    name: ProjectName = Field(description="Project name shown in the Studio list")
    aspect: AspectName = Field(default="16:9", description="Canvas aspect ratio")
    fps: TimelineFps = Field(default=30, description="Frames per second of the timeline and the export")


class ProjectRenameRequest(StrictModel):
    name: ProjectName
    base_version: Version = Field(description="The project version the change is based on")


class RevisionCreateRequest(StrictModel):
    base_version: Version = Field(description="The project version the operations were computed against")
    ops: Annotated[list[StudioOp], Field(min_length=1, max_length=200)] = Field(
        description="Timeline operations, applied in order as one all-or-nothing revision"
    )
    summary: Summary = Field(default="", description="Short label for the version history")


class HistoryRequest(StrictModel):
    base_version: Version


class RestoreRequest(StrictModel):
    base_version: Version
    number: Version = Field(description="The revision number whose timeline is restored")


class JobImportRequest(StrictModel):
    job_id: UUID = Field(description="A completed video of yours")
    aspect: AspectName | None = Field(default=None, description="Rendition to import; defaults to the project aspect")


class ExportEstimateRequest(StrictModel):
    resolution: ExportResolution = ExportResolution.FULL_HD


class ExportCreateRequest(StrictModel):
    resolution: ExportResolution = Field(
        default=ExportResolution.FULL_HD, description="Shorter side of the export, 720p or 1080p"
    )
    base_version: Version | None = Field(
        default=None, description="When set, the export is refused if the project moved past this version"
    )


class AgentTurnCreateRequest(StrictModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_CHARS)]
    base_version: Version = Field(description="The project version the user was looking at")


class AssetView(ResponseModel):
    id: UUID
    kind: Literal["video", "audio", "image"]
    source: AssetSource
    status: AssetStatus
    label: str
    duration_ms: int | None
    width: int | None
    height: int | None
    has_audio: bool
    transcript: TranscriptStatus
    thumbnail_count: int
    error_code: str | None = None
    proxy_url: str | None = Field(default=None, description="Signed edit proxy, 720p H.264 and AAC with 1 s keyframes")
    poster_url: str | None = None
    thumbnails_url: str | None = Field(default=None, description="Signed strip of thumbnailCount frames side by side")
    waveform_url: str | None = Field(default=None, description="Signed waveform peaks JSON")
    created_at: datetime
    updated_at: datetime


class AssetList(ResponseModel):
    items: list[AssetView]


class ProjectSummaryView(ResponseModel):
    id: UUID
    name: str
    aspect: AspectName
    fps: int
    duration_ms: int
    version: int
    created_at: datetime
    updated_at: datetime


class ProjectPage(CursorPage[ProjectSummaryView]):
    pass


class ProjectView(ResponseModel):
    id: UUID
    name: str
    aspect: AspectName
    fps: int
    width: int
    height: int
    duration_ms: int
    version: int
    document: TimelineDocument
    assets: list[AssetView]
    can_undo: bool
    can_redo: bool
    media_expires_at: datetime = Field(description="When the signed media URLs in this response stop working")
    created_at: datetime
    updated_at: datetime


class StudioRevisionView(ResponseModel):
    number: int
    author: RevisionAuthor
    kind: RevisionKind
    summary: str
    target_number: int | None = None
    op_count: int
    created_at: datetime


class RevisionPage(CursorPage[StudioRevisionView]):
    pass


class RevisionDetailView(StudioRevisionView):
    ops: list[StoredOp]


class RevisionResultView(ResponseModel):
    revision: StudioRevisionView
    ops: list[StoredOp] = Field(description="The operations as applied, with server-assigned ids and captions")
    project: ProjectView


class ExportCredentialsView(ResponseModel):
    status: Literal["unsigned", "verified", "failed"]
    trust: Literal["trusted", "untrusted"] | None = None


class ExportEstimateView(ResponseModel):
    resolution: ExportResolution
    duration_ms: int
    width: int
    height: int
    credits: int


class ExportView(ResponseModel):
    id: UUID
    project_id: UUID
    project_version: int
    status: ExportStatus
    progress: int
    resolution: ExportResolution
    width: int
    height: int
    duration_ms: int
    credits_estimated: int
    credits_reserved: int
    credits_charged: int | None = None
    ai_disclosure: Literal["ai_assisted", "realistic_synthetic"] | None = None
    content_credentials: ExportCredentialsView
    video_url: str | None = Field(default=None, description="Signed URL of the signed MP4 once delivered")
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    delivered_at: datetime | None = Field(
        default=None, description="When the signed MP4 became available; videoUrl is set only after this"
    )


class ExportPage(CursorPage[ExportView]):
    pass
