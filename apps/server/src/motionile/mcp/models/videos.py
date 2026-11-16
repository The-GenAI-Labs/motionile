from typing import Literal
from uuid import UUID

from pydantic import Field

from motionile.engine.ai.storyboard_v3 import Claim
from motionile.mcp.models.common import PageInfo, PageInput, ToolInput, ToolOutput
from motionile.modules.generation import ValidationIssueView

type VideoStatus = Literal[
    "queued",
    "planning",
    "awaiting_approval",
    "held",
    "voicing",
    "generating",
    "validating",
    "rendering",
    "completed",
    "failed",
    "cancelled",
]
type AspectChoice = Literal["16:9", "9:16", "1:1"]
type ConfirmationOutcome = Literal["done", "declined", "cancelled"]


class ListVideosInput(PageInput):
    status: VideoStatus | None = Field(default=None, description="Only videos in this status")


class VideoSummary(ToolOutput):
    id: str
    title: str
    status: str
    stage: str | None
    created_at: str
    completed_at: str | None
    credits_charged: int | None
    web_url: str
    resource_uri: str


class VideoList(PageInfo):
    videos: list[VideoSummary]


class VideoIdInput(ToolInput):
    video_id: UUID = Field(description="The video ID from create_video or list_videos")


class GetVideoInput(VideoIdInput):
    pass


class VideoError(ToolOutput):
    code: str
    title: str | None
    message: str | None


class Rendition(ToolOutput):
    id: str
    aspect: str
    width: int
    height: int
    duration_seconds: float | None
    url: str
    poster_url: str | None
    expires_in_seconds: int


class UsedMemory(ToolOutput):
    id: str
    kind: str


class UsedSource(ToolOutput):
    title: str
    uri: str | None


class UsedSkill(ToolOutput):
    name: str
    slug: str
    version: int


class VideoCredits(ToolOutput):
    estimated: int
    reserved: int
    charged: int | None


class VideoValidation(ToolOutput):
    valid: bool
    errors: int
    warnings: int
    issues: list[ValidationIssueView]


class VideoHold(ToolOutput):
    reason: str
    held_at: str
    expires_at: str | None = Field(description="The video fails and its credits are released if not reviewed by then")


class VideoMediaItem(ToolOutput):
    scene_id: str
    request_id: str
    role: str
    status: str
    source: str | None
    failure_code: str | None = Field(default=None, description="Why the request fell back to a code-only element")


class VideoMedia(ToolOutput):
    option: str
    generated_images_reserved: int
    requested: int
    ready: int
    fallback: int
    generated: int
    stock: int
    uploaded: int
    items: list[VideoMediaItem]


class VideoRender(ToolOutput):
    status: str = Field(description="queued, preparing, voicing, mixing, capturing, encoding, finalizing or final")
    stage: str | None
    progress: int = Field(description="0 to 100; subscribe to motionile://videos/{id} for updates while rendering")


class VideoDetail(ToolOutput):
    id: str
    title: str
    status: str
    stage: str | None
    terminal: bool
    error: VideoError | None
    fallback_scene_ids: list[str]
    renditions: list[Rendition]
    subtitles_url: str | None
    share_url: str | None
    web_url: str
    resource_uri: str
    parent_video_id: str | None
    credits: VideoCredits
    used_memories: list[UsedMemory]
    used_sources: list[UsedSource]
    used_skills: list[UsedSkill]
    poll_after_seconds: int | None
    video_type: str
    brand_profile_id: str | None = None
    ai_disclosure: str | None = Field(
        default=None,
        description="ai_assisted or realistic_synthetic once completed; platforms label the posts accordingly",
    )
    hold: VideoHold | None = Field(default=None, description="Set while a safety review holds the video")
    media: VideoMedia | None = None
    claims: int = Field(default=0, description="Facts the storyboard states with their recorded source")
    claim_details: list[Claim] = Field(
        default_factory=list[Claim], description="Each stated fact with its source and the scenes that show it"
    )
    validation: VideoValidation | None = None
    render: VideoRender | None = Field(default=None, description="Render progress while the video is being rendered")


class CancelVideoInput(VideoIdInput):
    pass


class VideoState(ToolOutput):
    id: str
    status: str
    stage: str | None
    cancel_requested: bool
    web_url: str


class DeleteVideoInput(VideoIdInput):
    pass


class DeleteResult(ToolOutput):
    video_id: str
    deleted: bool
    outcome: ConfirmationOutcome


class VideoBrief(ToolOutput):
    id: str
    title: str
    status: str
    created_at: str


class CreateShareLinkInput(VideoIdInput):
    aspect: AspectChoice | None = Field(default=None, description="Which rendition to share; 16:9 when omitted")
    allow_indexing: bool = Field(default=False, description="Let search engines index the share page")


class ShareLink(ToolOutput):
    video_id: str
    url: str
    aspect: str
    allow_indexing: bool
    created_at: str


class RevokeShareLinkInput(VideoIdInput):
    pass


class RevokeResult(ToolOutput):
    video_id: str
    revoked_links: int
