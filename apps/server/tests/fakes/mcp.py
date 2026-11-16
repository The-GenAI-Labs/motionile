from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from tests.scene_support import make_storyboard

from motionile.core.clock import FrozenClock
from motionile.core.errors import AppError, ConflictError, NotFoundError, ValidationAppError
from motionile.engine.ai.byom.checks import SubmissionProblem
from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.ai.storyboard_v3 import StoryboardV3
from motionile.engine.studio import TimelineDocument
from motionile.mcp.backend.creation import rejection, scene_timings
from motionile.mcp.context import Runtime
from motionile.mcp.errors import BearerRejectedError, DailyLimitReachedError, ToolFailed
from motionile.mcp.links import WebLinks, publication_uri, video_uri
from motionile.mcp.models.account import Quote, VoiceItem, VoiceList, Wallet
from motionile.mcp.models.brand import BrandColors, BrandProfileItem, BrandProfileList
from motionile.mcp.models.catalog import (
    CategoryNode,
    CategoryTree,
    SubcategoryNode,
    TopicDetail,
    TopicPath,
    TopicSummary,
)
from motionile.mcp.models.creation import (
    ApproveStoryboardInput,
    CreateVideoInput,
    RegenerateStoryboardInput,
    RenderCustomVideoInput,
    ReviseVideoInput,
    ScenesReport,
    StoryboardDetail,
    StoryboardReport,
    StoryboardRules,
    UpdateStoryboardInput,
    ValidateScenesInput,
    ValidateStoryboardInput,
    VideoJob,
)
from motionile.mcp.models.knowledge import SourceItem, SourceList
from motionile.mcp.models.memory import MemoryItem, MemoryList
from motionile.mcp.models.publishing import (
    AccountItem,
    AccountList,
    DraftPublicationInput,
    DraftTarget,
    PublicationDraft,
    PublicationEstimate,
    PublicationStatusView,
    PublicationTargetStatus,
    PublishPlan,
    PublishPlanTarget,
    PublishResult,
    TargetDisclosure,
)
from motionile.mcp.models.skills import (
    AuthoringGuide,
    FormatItem,
    FormatList,
    SkillDocument,
    SkillItem,
    SkillList,
    StyleItem,
    StylePalette,
)
from motionile.mcp.models.studio import (
    EditStudioProjectInput,
    EditStudioProjectResult,
    ExportStudioProjectInput,
    StudioExportResult,
    StudioProjectDetail,
    StudioProjectList,
    StudioProjectSummary,
)
from motionile.mcp.models.videos import (
    Rendition,
    ShareLink,
    VideoBrief,
    VideoCredits,
    VideoDetail,
    VideoList,
    VideoState,
    VideoSummary,
)
from motionile.mcp.ports import Backends, GenerationQuote, ReplayClaim, ReservationHook, StoredResult
from motionile.mcp.principal import McpPrincipal
from motionile.mcp.scopes import SCOPES
from motionile.modules.generation import (
    ReportEntryView,
    SandboxSummaryView,
    SceneCheckView,
    SubmissionInvalidError,
)

NOW = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
USER_ID = UUID("0199eb00-0000-7000-8000-0000000000a1")
OTHER_USER_ID = UUID("0199eb00-0000-7000-8000-0000000000a2")
GRANT_ID = UUID("0199eb00-0000-7000-8000-0000000000b1")
VIDEO_ID = UUID("0199eb00-0000-7000-8000-0000000000c1")
NEW_VIDEO_ID = UUID("0199eb00-0000-7000-8000-0000000000c2")
PUBLICATION_ID = UUID("0199eb00-0000-7000-8000-0000000000d1")
RENDER_ID = UUID("0199eb00-0000-7000-8000-0000000000b9")
SOURCE_ID = UUID("0199eb00-0000-7000-8000-0000000000e1")
ACCOUNT_ID = UUID("0199eb00-0000-7000-8000-0000000000f1")
WEB_ORIGIN = "https://app.motionile.test"
MEDIA_ORIGIN = "https://cdn.motionile.test"
SIGNED_URL = f"{MEDIA_ORIGIN}/media/u/{USER_ID}/r/video.mp4?Expires=1&Signature=abc&Key-Pair-Id=K1"
PUBLIC_SUMMARY = "A calm dark style with one accent colour and clean typography."
PUBLISH_CREDITS = 12
QUOTE_CREDITS = 40
STORYBOARD_SCENES = ("intro", "middle", "outro")
BRAND_PROFILE_ID = UUID("0199eb00-0000-7000-8000-0000000000f2")


def principal(*scopes: str, user_id: UUID = USER_ID, limit: int | None = 100) -> McpPrincipal:
    return McpPrincipal(
        user_id=user_id,
        scopes=frozenset(scopes or SCOPES),
        grant_id=GRANT_ID,
        client_id="https://claude.ai/oauth/mcp-oauth-client-metadata",
        client_name="Claude",
        daily_credit_limit=limit,
    )


def topic_summary() -> TopicSummary:
    return TopicSummary(
        id="topic-1",
        title="Redis caching",
        summary="How a cache answers repeated reads quickly.",
        difficulty="beginner",
        suggested_duration_seconds=60,
        path=TopicPath(category="computing", subcategory="databases", topic="redis-caching"),
        url=f"{WEB_ORIGIN}/explore/computing/databases/redis-caching",
    )


class FakeCatalog:
    async def tree(self) -> CategoryTree:
        return CategoryTree(
            categories=[
                CategoryNode(
                    slug="computing",
                    name="Computing",
                    description=None,
                    subcategories=[SubcategoryNode(slug="databases", name="Databases", description=None)],
                )
            ]
        )

    async def search(self, query: str, limit: int) -> list[TopicSummary]:
        return [topic_summary()][:limit] if "redis" in query.lower() else []

    async def topic(self, category: str, subcategory: str, topic: str) -> TopicDetail:
        if (category, subcategory, topic) != ("computing", "databases", "redis-caching"):
            raise NotFoundError(code="catalog_path_not_found")
        return TopicDetail(
            topic=topic_summary(),
            category_name="Computing",
            subcategory_name="Databases",
            skill_hints=["diagram"],
            related=[],
        )


class FakeSkills:
    def __init__(self, guide: AuthoringGuide) -> None:
        self._guide = guide

    async def styles(self, user_id: UUID) -> list[StyleItem]:
        del user_id
        palette = StylePalette(background="#0e0e10", surface="#16161a", text="#f2f2f3", accent="#fafafa")
        return [
            StyleItem(slug="minimal-dark", name="Minimal dark", description="Calm", owner="system", palette=palette)
        ]

    async def skills(self, user_id: UUID, layer: str | None, cursor: str | None, limit: int) -> SkillList:
        del user_id, layer, cursor, limit
        return SkillList(
            skills=[
                SkillItem(
                    slug="minimal-dark",
                    name="Minimal dark",
                    description="Calm",
                    layer="style",
                    owner="system",
                    enabled=True,
                    resource_uri="motionile://skills/minimal-dark",
                ),
                SkillItem(
                    slug="my-notes",
                    name="My notes",
                    description="Mine",
                    layer="domain",
                    owner="user",
                    enabled=True,
                    resource_uri="motionile://skills/my-notes",
                ),
            ],
            next_cursor=None,
        )

    async def skill(self, user_id: UUID, slug: str) -> SkillDocument:
        del user_id
        if slug == "minimal-dark":
            return SkillDocument(
                slug=slug,
                name="Minimal dark",
                description="Calm",
                layer="style",
                owner="system",
                version=1,
                content_kind="public_summary",
                content=PUBLIC_SUMMARY,
            )
        if slug == "kinetic-typography":
            return SkillDocument(
                slug=slug,
                name="Kinetic typography",
                description="Moving words",
                layer="visual",
                owner="system",
                version=1,
                content_kind="unavailable",
                content=None,
            )
        if slug == "my-notes":
            return SkillDocument(
                slug=slug,
                name="My notes",
                description="Mine",
                layer="domain",
                owner="user",
                version=2,
                content_kind="full",
                content="Use my company's terms.",
            )
        raise NotFoundError(code="skill_not_found")

    async def formats(self) -> FormatList:
        return FormatList(
            formats=[
                FormatItem(
                    slug="educational-explainer",
                    title="Educational explainer",
                    description="Explains a concept step by step",
                    duration_presets_seconds=[30, 60, 90],
                    default_aspects=["16:9"],
                    fields_kind="none",
                    promotional=False,
                    hook_window_ms=None,
                    single_cta=False,
                    numbered_steps=False,
                    max_media_requests=6,
                    is_default=True,
                ),
                FormatItem(
                    slug="product-demo",
                    title="Product demo",
                    description="Shows a product's key features",
                    duration_presets_seconds=[30, 45, 60],
                    default_aspects=["9:16"],
                    fields_kind="product",
                    promotional=True,
                    hook_window_ms=3000,
                    single_cta=True,
                    numbered_steps=False,
                    max_media_requests=6,
                    is_default=False,
                ),
            ],
            default_video_type="educational-explainer",
        )

    def authoring_guide(self) -> AuthoringGuide:
        return self._guide


@dataclass
class FakeBrand:
    owner: UUID = USER_ID
    calls: list[tuple[str | None, int]] = field(default_factory=list[tuple[str | None, int]])

    async def profiles(self, user_id: UUID, cursor: str | None, limit: int) -> BrandProfileList:
        self.calls.append((cursor, limit))
        profiles = (
            [
                BrandProfileItem(
                    id=str(BRAND_PROFILE_ID),
                    name="Acme",
                    is_default=True,
                    niche="Developer tools",
                    audience="Backend engineers",
                    tone="friendly",
                    language="en",
                    colors=BrandColors(
                        background="#0E0E10",
                        surface="#16161A",
                        text="#F2F2F3",
                        muted="#A1A1AA",
                        accent="#7C5CFF",
                        secondary="#22D3EE",
                    ),
                    heading_font="inter",
                    body_font="inter",
                    has_logo=True,
                    intro=True,
                    end_card=True,
                    watermark=False,
                    default_hashtags=["acme"],
                    pronunciations=2,
                    web_url=f"{WEB_ORIGIN}/brand/{BRAND_PROFILE_ID}",
                )
            ]
            if user_id == self.owner
            else []
        )
        return BrandProfileList(profiles=profiles, next_cursor=None, manage_url=f"{WEB_ORIGIN}/brand")


@dataclass
class FakeScreen:
    refusal: AppError | None = None
    screened: list[list[str]] = field(default_factory=list[list[str]])

    async def screen(self, principal: McpPrincipal, texts: Sequence[str]) -> None:
        del principal
        self.screened.append(list(texts))
        if self.refusal is not None:
            raise self.refusal


@dataclass
class FakeAccount:
    available: int = 500
    credits: int = QUOTE_CREDITS
    quotes: list[GenerationQuote] = field(default_factory=list[GenerationQuote])

    async def voices(
        self, user_id: UUID, language: str | None, kind: str | None, cursor: str | None, limit: int
    ) -> VoiceList:
        del user_id, language, kind, cursor, limit
        voice = VoiceItem(
            id="voice-1", name="Ava", kind="builtin", language="en", tags=[], is_default=True, preview_url=None
        )
        return VoiceList(voices=[voice], default_voice_id="voice-1", next_cursor=None)

    async def wallet(self, user_id: UUID) -> Wallet:
        del user_id
        return Wallet(available=self.available, reserved=0, balance=self.available, expiring_soon=[])

    async def quote(self, user_id: UUID, request: GenerationQuote) -> Quote:
        del user_id
        self.quotes.append(request)
        return Quote(
            kind=request.kind,
            credits=self.credits,
            available_credits=self.available,
            affordable=self.available >= self.credits,
            breakdown={"seconds": 60},
        )


def video_detail(video_id: UUID) -> VideoDetail:
    return VideoDetail(
        id=str(video_id),
        title="Redis caching",
        status="completed",
        stage=None,
        terminal=True,
        error=None,
        fallback_scene_ids=[],
        renditions=[
            Rendition(
                id="rendition-1",
                aspect="16:9",
                width=1920,
                height=1080,
                duration_seconds=60.0,
                url=SIGNED_URL,
                poster_url=None,
                expires_in_seconds=900,
            )
        ],
        subtitles_url=None,
        share_url=None,
        web_url=f"{WEB_ORIGIN}/jobs/{video_id}",
        resource_uri=video_uri(video_id),
        parent_video_id=None,
        credits=VideoCredits(estimated=40, reserved=0, charged=38),
        used_memories=[],
        used_sources=[],
        used_skills=[],
        poll_after_seconds=None,
        video_type="educational-explainer",
        ai_disclosure="ai_assisted",
    )


@dataclass
class FakeVideos:
    owner: UUID = USER_ID
    deleted: list[UUID] = field(default_factory=list[UUID])
    cancelled: list[UUID] = field(default_factory=list[UUID])

    def _require(self, user_id: UUID, video_id: UUID) -> None:
        if user_id != self.owner or video_id != VIDEO_ID or video_id in self.deleted:
            raise NotFoundError(code="job_not_found")

    async def page(self, user_id: UUID, status: str | None, cursor: str | None, limit: int) -> VideoList:
        del status, cursor, limit
        if user_id != self.owner:
            return VideoList(videos=[], next_cursor=None)
        summary = VideoSummary(
            id=str(VIDEO_ID),
            title="Redis caching",
            status="completed",
            stage=None,
            created_at=NOW.isoformat(),
            completed_at=NOW.isoformat(),
            credits_charged=38,
            web_url=f"{WEB_ORIGIN}/jobs/{VIDEO_ID}",
            resource_uri=video_uri(VIDEO_ID),
        )
        return VideoList(videos=[summary], next_cursor=None)

    async def get(self, user_id: UUID, video_id: UUID) -> VideoDetail:
        self._require(user_id, video_id)
        return video_detail(video_id)

    async def brief(self, user_id: UUID, video_id: UUID) -> VideoBrief:
        self._require(user_id, video_id)
        return VideoBrief(id=str(video_id), title="Redis caching", status="completed", created_at=NOW.isoformat())

    async def cancel(self, principal: McpPrincipal, video_id: UUID) -> VideoState:
        self._require(principal.user_id, video_id)
        self.cancelled.append(video_id)
        return VideoState(
            id=str(video_id), status="cancelled", stage=None, cancel_requested=True, web_url=f"{WEB_ORIGIN}/jobs/x"
        )

    async def delete(self, principal: McpPrincipal, video_id: UUID) -> None:
        self._require(principal.user_id, video_id)
        self.deleted.append(video_id)

    async def share(self, user_id: UUID, video_id: UUID, aspect: str | None, allow_indexing: bool) -> ShareLink:
        self._require(user_id, video_id)
        return ShareLink(
            video_id=str(video_id),
            url=f"{WEB_ORIGIN}/s/abc",
            aspect=aspect or "16:9",
            allow_indexing=allow_indexing,
            created_at=NOW.isoformat(),
        )

    async def revoke_share(self, user_id: UUID, video_id: UUID) -> int:
        self._require(user_id, video_id)
        return 1

    async def owns(self, user_id: UUID, video_id: UUID) -> bool:
        return user_id == self.owner and video_id == VIDEO_ID

    async def video_of_render(self, render_id: UUID) -> UUID | None:
        return VIDEO_ID if render_id == RENDER_ID else None


def sample_storyboard() -> Storyboard:
    return make_storyboard(list(STORYBOARD_SCENES), aspects=("16:9",), title="Redis caching")


def started_job(
    video_id: UUID,
    *,
    kind: str,
    status: str = "queued",
    review: bool = False,
    parent: UUID | None = None,
) -> VideoJob:
    return VideoJob.model_validate(
        {
            "id": str(video_id),
            "title": "Redis caching",
            "status": status,
            "stage": None,
            "terminal": False,
            "kind": kind,
            "reviewStoryboard": review,
            "estimatedCredits": QUOTE_CREDITS,
            "reservedCredits": QUOTE_CREDITS,
            "parentVideoId": str(parent) if parent is not None else None,
            "pollAfterSeconds": 10,
            "nextStep": "Poll get_video every 10 seconds until terminal is true, then share the player link.",
            "webUrl": f"{WEB_ORIGIN}/jobs/{video_id}",
            "resourceUri": video_uri(video_id),
        }
    )


@dataclass
class FakeCreation:
    owner: UUID = USER_ID
    reserve_amount: int = QUOTE_CREDITS
    reject_custom: bool = False
    status: str = "awaiting_approval"
    version: int = 1
    approved: bool = False
    content: Storyboard | StoryboardV3 = field(default_factory=sample_storyboard)
    created: list[tuple[str, str, int]] = field(default_factory=list[tuple[str, str, int]])
    regenerations: list[str] = field(default_factory=list[str])
    validations: list[str] = field(default_factory=list[str])

    def _require(self, user_id: UUID, video_id: UUID) -> None:
        if user_id != self.owner or video_id not in {VIDEO_ID, NEW_VIDEO_ID}:
            raise NotFoundError(code="job_not_found")

    def _editable(self, expected_version: int) -> None:
        if self.status != "awaiting_approval" or self.approved:
            raise ConflictError(code="storyboard_not_editable")
        if expected_version != self.version:
            raise ConflictError(code="storyboard_version_conflict")

    async def create(
        self, principal: McpPrincipal, request: CreateVideoInput, *, on_reserved: ReservationHook
    ) -> VideoJob:
        del principal
        await on_reserved(FakeSession(), NEW_VIDEO_ID, self.reserve_amount)
        self.created.append(("create", request.idempotency_key, request.max_credits))
        return started_job(NEW_VIDEO_ID, kind="motionile_ai", review=request.options.review_storyboard)

    async def revise(
        self, principal: McpPrincipal, request: ReviseVideoInput, *, on_reserved: ReservationHook
    ) -> VideoJob:
        self._require(principal.user_id, request.video_id)
        await on_reserved(FakeSession(), NEW_VIDEO_ID, self.reserve_amount)
        self.created.append(("revise", request.idempotency_key, request.max_credits))
        return started_job(NEW_VIDEO_ID, kind="revision", parent=request.video_id)

    async def render_custom(
        self, principal: McpPrincipal, request: RenderCustomVideoInput, *, on_reserved: ReservationHook
    ) -> VideoJob:
        del principal
        if self.reject_custom:
            problem = SubmissionProblem(path="scenes.0", code="builder_syntax", message="Unexpected token")
            raise ToolFailed(rejection(SubmissionInvalidError([problem])))
        await on_reserved(FakeSession(), NEW_VIDEO_ID, self.reserve_amount)
        self.created.append(("custom", request.idempotency_key, request.max_credits))
        return started_job(NEW_VIDEO_ID, kind="custom")

    def _detail(self, video_id: UUID) -> StoryboardDetail:
        return StoryboardDetail(
            video_id=str(video_id),
            video_status=self.status,
            version=self.version,
            approved=self.approved,
            editable=self.status == "awaiting_approval" and not self.approved,
            origin="planner",
            valid=True,
            total_seconds=self.content.target_duration_ms / 1000,
            scenes=scene_timings(self.content),
            issues=[],
            limits=StoryboardRules(
                min_scenes=2,
                max_scenes=12,
                duration_tolerance_percent=10,
                min_words_per_second=2.0,
                max_words_per_second=2.8,
            ),
            video_type=self.content.video_type if isinstance(self.content, StoryboardV3) else None,
            claims=list(self.content.claims) if isinstance(self.content, StoryboardV3) else [],
            content=self.content,
            updated_at=NOW.isoformat(),
            web_url=f"{WEB_ORIGIN}/jobs/{video_id}",
            resource_uri=video_uri(video_id),
        )

    async def storyboard(self, user_id: UUID, video_id: UUID) -> StoryboardDetail:
        self._require(user_id, video_id)
        return self._detail(video_id)

    async def update_storyboard(self, user_id: UUID, request: UpdateStoryboardInput) -> StoryboardDetail:
        self._require(user_id, request.video_id)
        self._editable(request.expected_version)
        self.content = request.content
        self.version += 1
        return self._detail(request.video_id)

    async def regenerate_storyboard(self, user_id: UUID, request: RegenerateStoryboardInput) -> VideoJob:
        self._require(user_id, request.video_id)
        if self.status != "awaiting_approval":
            raise ConflictError(code="storyboard_not_editable")
        self.regenerations.append(request.instructions)
        self.status = "planning"
        return started_job(request.video_id, kind="motionile_ai", status="planning", review=True)

    async def approve_storyboard(self, user_id: UUID, request: ApproveStoryboardInput) -> VideoJob:
        self._require(user_id, request.video_id)
        self._editable(request.expected_version)
        self.approved = True
        self.status = "voicing"
        return started_job(request.video_id, kind="motionile_ai", status="voicing", review=True)

    async def validate_storyboard(self, user_id: UUID, request: ValidateStoryboardInput) -> StoryboardReport:
        del user_id
        self.validations.append("storyboard")
        seconds = request.storyboard.target_duration_ms / 1000
        return StoryboardReport(
            valid=True,
            errors=[],
            warnings=[],
            target_duration_seconds=seconds,
            estimated_duration_seconds=seconds,
            scenes=[],
            next_step="The storyboard is valid.",
        )

    async def validate_scenes(self, user_id: UUID, request: ValidateScenesInput) -> ScenesReport:
        del user_id
        self.validations.append("scenes")
        aspect = request.aspect or request.storyboard.aspects[0]
        broken = [module.scene_id for module in request.scenes if "syntax error" in module.builder]
        return ScenesReport(
            valid=not broken,
            sandbox_checked=not broken,
            narration_timing="estimated",
            errors=[
                ReportEntryView(path=f"scenes.{scene_id}", code="builder_syntax", message="Unexpected token")
                for scene_id in broken
            ],
            scenes=[
                SceneCheckView(scene_id=module.scene_id, valid=module.scene_id not in broken, issues=[])
                for module in request.scenes
            ],
            document_issues=[],
            sandbox=SandboxSummaryView(
                checked=not broken,
                outcome="not_run" if broken else "passed",
                aspect=aspect,
                errors=0,
                warnings=0,
            ),
            next_step="Fix the reported scenes." if broken else "The scenes passed.",
        )


def source_item(url: str = "https://example.com/redis") -> SourceItem:
    return SourceItem(
        id=str(SOURCE_ID),
        kind="url",
        title=None,
        uri=url,
        status="pending",
        error_code=None,
        chunk_count=0,
        fetched_at=None,
        created_at=NOW.isoformat(),
    )


@dataclass
class FakeKnowledge:
    added: list[str] = field(default_factory=list[str])

    async def page(self, user_id: UUID, status: str | None, cursor: str | None, limit: int) -> SourceList:
        del user_id, status, cursor, limit
        return SourceList(sources=[source_item()], next_cursor=None)

    async def get(self, user_id: UUID, source_id: UUID) -> SourceItem:
        if user_id != USER_ID or source_id != SOURCE_ID:
            raise NotFoundError(code="knowledge_source_not_found")
        return source_item()

    async def add_url(self, user_id: UUID, url: str) -> SourceItem:
        del user_id
        self.added.append(url)
        return source_item(url)


@dataclass
class FakeMemory:
    saved: list[tuple[str, bool]] = field(default_factory=list[tuple[str, bool]])

    async def active(self, user_id: UUID, kind: str | None, cursor: str | None, limit: int) -> MemoryList:
        del user_id, kind, cursor, limit
        return MemoryList(memories=[], next_cursor=None)

    async def add(self, user_id: UUID, content: str, kind: str, *, proposed: bool) -> MemoryItem:
        del user_id
        self.saved.append((content, proposed))
        return MemoryItem(
            id="memory-1",
            kind=kind,
            content=content,
            status="proposed" if proposed else "active",
            created_at=NOW.isoformat(),
            last_used_at=None,
        )


STUDIO_PROJECT = UUID("0190b5b2-8c1e-7d6a-9f3e-2b1c4d5e6f70")
STUDIO_EXPORT_CREDITS = 4


def studio_detail(version: int = 3) -> StudioProjectDetail:
    document = TimelineDocument(name="Launch film")
    return StudioProjectDetail(
        id=str(STUDIO_PROJECT),
        name=document.name,
        aspect=document.aspect,
        fps=document.fps,
        duration_ms=0,
        version=version,
        document=document,
        assets=[],
        exports=[],
        can_undo=False,
        can_redo=False,
        web_url=f"{WEB_ORIGIN}/studio/{STUDIO_PROJECT}",
    )


@dataclass
class FakeStudio:
    credits: int = STUDIO_EXPORT_CREDITS
    edits: list[EditStudioProjectInput] = field(default_factory=list[EditStudioProjectInput])
    exported: list[tuple[UUID, int]] = field(default_factory=list[tuple[UUID, int]])
    reserved_by_hook: list[int] = field(default_factory=list[int])

    async def projects(self, user_id: UUID, cursor: str | None, limit: int) -> StudioProjectList:
        del user_id, cursor, limit
        detail = studio_detail()
        return StudioProjectList(
            projects=[
                StudioProjectSummary(
                    id=detail.id,
                    name=detail.name,
                    aspect=detail.aspect,
                    duration_ms=detail.duration_ms,
                    version=detail.version,
                    updated_at=NOW.isoformat(),
                    web_url=detail.web_url,
                )
            ],
            next_cursor=None,
        )

    async def project(self, user_id: UUID, project_id: UUID) -> StudioProjectDetail:
        del user_id
        if project_id != STUDIO_PROJECT:
            raise NotFoundError(code="studio_project_not_found")
        return studio_detail()

    async def edit(self, user_id: UUID, args: EditStudioProjectInput) -> EditStudioProjectResult:
        del user_id
        self.edits.append(args)
        return EditStudioProjectResult(
            revision_number=args.base_version + 1,
            version=args.base_version + 1,
            op_count=len(args.ops),
            summary=args.summary or "Edited the timeline",
            project=studio_detail(args.base_version + 1),
        )

    async def estimate(self, user_id: UUID, project_id: UUID, resolution: str) -> int:
        del user_id, project_id, resolution
        return self.credits

    async def export(
        self, user_id: UUID, args: ExportStudioProjectInput, *, on_reserved: ReservationHook
    ) -> StudioExportResult:
        del user_id
        export_id = UUID(int=len(self.exported) + 1)
        await on_reserved(cast("AsyncSession", None), export_id, self.credits)
        self.reserved_by_hook.append(self.credits)
        self.exported.append((args.project_id, self.credits))
        return StudioExportResult(
            export_id=str(export_id),
            project_id=str(args.project_id),
            status="queued",
            resolution=args.resolution,
            credits_reserved=self.credits,
            poll_after_seconds=10,
            web_url=f"{WEB_ORIGIN}/studio/{args.project_id}",
        )


@dataclass
class FakePublishing:
    credits: int = PUBLISH_CREDITS
    status: str = "draft"
    valid: bool = True
    disclosure_required: bool = False
    drafts: list[DraftPublicationInput] = field(default_factory=list[DraftPublicationInput])
    published: list[tuple[UUID, int]] = field(default_factory=list[tuple[UUID, int]])
    reserved_by_hook: list[int] = field(default_factory=list[int])

    async def accounts(self, user_id: UUID, cursor: str | None, limit: int) -> AccountList:
        del user_id, cursor, limit
        account = AccountItem(
            id=str(ACCOUNT_ID), platform="linkedin", display_name="Me", handle="me", status="active", usable=True
        )
        return AccountList(accounts=[account], next_cursor=None, connect_url=f"{WEB_ORIGIN}/settings/connections")

    async def draft(self, principal: McpPrincipal, request: DraftPublicationInput) -> PublicationDraft:
        del principal
        self.drafts.append(request)
        if self.disclosure_required and request.ai_disclosure is False:
            raise ValidationAppError(
                "This video must be labelled as made with AI on this platform; the label cannot be removed.",
                code="disclosure_required",
            )
        applied = self.disclosure_required or bool(request.ai_disclosure)
        return PublicationDraft(
            publication_id=str(PUBLICATION_ID),
            video_id=str(request.video_id),
            status="draft",
            scheduled_at=None,
            valid=True,
            targets=[
                DraftTarget(
                    target_id="target-1",
                    account_id=str(ACCOUNT_ID),
                    platform="linkedin",
                    aspect="16:9",
                    title=None,
                    caption="Learn Redis caching in a minute.",
                    hashtags=["redis"],
                    disclosure=TargetDisclosure(
                        required=self.disclosure_required,
                        applied=applied,
                        method="caption_line" if applied else None,
                        field=None,
                        locked=self.disclosure_required,
                    ),
                    valid=True,
                    issues=[],
                )
            ],
            estimate=PublicationEstimate(total_credits=self.credits, available_credits=500, affordable=True),
            composer_url=f"{WEB_ORIGIN}/publish/{request.video_id}?publication={PUBLICATION_ID}",
            resource_uri=publication_uri(PUBLICATION_ID),
        )

    async def plan(self, user_id: UUID, publication_id: UUID) -> PublishPlan:
        if user_id != USER_ID or publication_id != PUBLICATION_ID:
            raise NotFoundError(code="publication_not_found")
        return PublishPlan(
            publication_id=str(publication_id),
            status=self.status,
            scheduled_at=None,
            timezone="UTC",
            targets=[
                PublishPlanTarget(
                    platform="linkedin",
                    account="Me",
                    title=None,
                    caption="Learn Redis caching.",
                    ai_label=self.disclosure_required,
                )
            ],
            credits=self.credits,
            valid=self.valid,
        )

    async def publish(
        self, principal: McpPrincipal, publication_id: UUID, *, max_credits: int, on_reserved: ReservationHook
    ) -> PublishResult:
        await on_reserved(FakeSession(), publication_id, self.credits)
        self.published.append((publication_id, max_credits))
        self.status = "publishing"
        del principal
        return PublishResult(
            publication_id=str(publication_id),
            outcome="publishing",
            status="publishing",
            scheduled_at=None,
            credits_reserved=self.credits,
            poll_after_seconds=15,
            web_url=f"{WEB_ORIGIN}/publications/{publication_id}",
            resource_uri=publication_uri(publication_id),
        )

    async def get(self, user_id: UUID, publication_id: UUID) -> PublicationStatusView:
        if user_id != USER_ID or publication_id != PUBLICATION_ID:
            raise NotFoundError(code="publication_not_found")
        return PublicationStatusView(
            publication_id=str(publication_id),
            video_id=str(VIDEO_ID),
            status=self.status,
            scheduled_at=None,
            targets=[
                PublicationTargetStatus(
                    target_id="target-1",
                    platform="linkedin",
                    status="published",
                    post_url="https://www.linkedin.com/feed/update/1",
                    error=None,
                )
            ],
            credits_reserved=0,
            credits_charged=self.credits,
            terminal=True,
            poll_after_seconds=None,
            web_url=f"{WEB_ORIGIN}/publications/{publication_id}",
            resource_uri=publication_uri(publication_id),
        )

    async def owns(self, user_id: UUID, publication_id: UUID) -> bool:
        return user_id == USER_ID and publication_id == PUBLICATION_ID


class FakeSession(AsyncSession):
    def __init__(self) -> None:
        super().__init__()


@dataclass
class FakeSpend:
    remaining_credits: int | None = 100
    reserve_limit: int | None = None
    reservations: list[tuple[str, str, UUID, int]] = field(default_factory=list[tuple[str, str, UUID, int]])

    async def remaining(self, principal: McpPrincipal) -> int | None:
        del principal
        return self.remaining_credits

    async def reserve(  # noqa: PLR0913
        self,
        session: AsyncSession,
        principal: McpPrincipal,
        *,
        tool: str,
        reference_type: str,
        reference_id: UUID,
        amount: int,
    ) -> None:
        del session, principal
        limit = self.reserve_limit if self.reserve_limit is not None else self.remaining_credits
        if limit is not None and amount > limit:
            raise DailyLimitReachedError(limit)
        self.reservations.append((tool, reference_type, reference_id, amount))


@dataclass
class FakeAuthenticator:
    tokens: dict[str, McpPrincipal] = field(default_factory=dict[str, McpPrincipal])

    async def authenticate(self, token: str) -> McpPrincipal:
        found = self.tokens.get(token)
        if found is None:
            raise BearerRejectedError
        return found


@dataclass
class FakeThrottle:
    limited: dict[str, int] = field(default_factory=dict[str, int])
    hits: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    async def retry_after(self, policy: str, principal: McpPrincipal) -> int | None:
        self.hits.append((policy, principal.key))
        return self.limited.get(policy)


@dataclass
class FakeAudit:
    entries: list[tuple[str, tuple[str, str] | None, dict[str, str | int]]] = field(
        default_factory=list[tuple[str, tuple[str, str] | None, dict[str, str | int]]]
    )

    async def record(
        self, principal: McpPrincipal, action: str, target: tuple[str, str] | None, metadata: dict[str, str | int]
    ) -> None:
        del principal
        self.entries.append((action, target, metadata))


@dataclass
class FakeMetrics:
    calls: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    def tool_call(self, tool: str, outcome: str) -> None:
        self.calls.append((tool, outcome))


@dataclass
class FakeKeyValue:
    clock: FrozenClock
    values: dict[str, tuple[bytes, datetime]] = field(default_factory=dict[str, tuple[bytes, datetime]])

    def _live(self, key: str) -> bytes | None:
        found = self.values.get(key)
        if found is None or found[1] <= self.clock.now():
            self.values.pop(key, None)
            return None
        return found[0]

    async def put(self, key: str, value: bytes, ttl: timedelta) -> None:
        self.values[key] = (value, self.clock.now() + ttl)

    async def get(self, key: str) -> bytes | None:
        return self._live(key)

    async def take(self, key: str) -> bytes | None:
        value = self._live(key)
        self.values.pop(key, None)
        return value

    async def claim(self, key: str, ttl: timedelta) -> bool:
        if self._live(key) is not None:
            return False
        await self.put(key, b"1", ttl)
        return True


@dataclass
class FakeReplays:
    records: dict[tuple[UUID, str, str], tuple[bytes, dict[str, object] | None]] = field(
        default_factory=dict[tuple[UUID, str, str], tuple[bytes, dict[str, object] | None]]
    )
    claims: dict[UUID, tuple[UUID, str, str]] = field(default_factory=dict[UUID, tuple[UUID, str, str]])

    async def lookup(self, user_id: UUID, scope: str, key: str, fingerprint: bytes) -> StoredResult | None:
        found = self.records.get((user_id, scope, key))
        if found is None or found[1] is None:
            return None
        if found[0] != fingerprint:
            raise NotFoundError(code="idempotency_key_reused")
        return StoredResult(found[1])

    async def claim(self, user_id: UUID, scope: str, key: str, fingerprint: bytes) -> ReplayClaim | StoredResult:
        stored = await self.lookup(user_id, scope, key, fingerprint)
        if stored is not None:
            return stored
        claim = ReplayClaim(UUID(int=len(self.claims) + 1))
        self.claims[claim.record_id] = (user_id, scope, key)
        self.records[(user_id, scope, key)] = (fingerprint, None)
        return claim

    async def complete(self, claim: ReplayClaim, body: dict[str, object]) -> None:
        target = self.claims.pop(claim.record_id)
        self.records[target] = (self.records[target][0], body)

    async def release(self, claim: ReplayClaim) -> None:
        target = self.claims.pop(claim.record_id)
        self.records.pop(target, None)


@dataclass
class World:
    runtime: Runtime
    brand: FakeBrand
    screen: FakeScreen
    videos: FakeVideos
    creation: FakeCreation
    knowledge: FakeKnowledge
    memory: FakeMemory
    publishing: FakePublishing
    studio: FakeStudio
    spend: FakeSpend
    throttle: FakeThrottle
    audit: FakeAudit
    metrics: FakeMetrics
    store: FakeKeyValue
    replays: FakeReplays
    clock: FrozenClock
    account: FakeAccount


def build_world(guide: AuthoringGuide, **overrides: Any) -> World:
    clock = FrozenClock(NOW)
    videos: FakeVideos = overrides.get("videos", FakeVideos())
    creation: FakeCreation = overrides.get("creation", FakeCreation())
    account: FakeAccount = overrides.get("account", FakeAccount())
    knowledge = FakeKnowledge()
    memory = FakeMemory()
    publishing: FakePublishing = overrides.get("publishing", FakePublishing())
    studio: FakeStudio = overrides.get("studio", FakeStudio())
    spend: FakeSpend = overrides.get("spend", FakeSpend())
    throttle = FakeThrottle()
    brand: FakeBrand = overrides.get("brand", FakeBrand())
    screen: FakeScreen = overrides.get("screen", FakeScreen())
    audit = FakeAudit()
    metrics = FakeMetrics()
    store = FakeKeyValue(clock)
    replays = FakeReplays()
    runtime = Runtime(
        backends=Backends(
            catalog=FakeCatalog(),
            skills=FakeSkills(guide),
            brand=brand,
            account=account,
            videos=videos,
            creation=creation,
            knowledge=knowledge,
            memory=memory,
            publishing=publishing,
            studio=studio,
        ),
        spend=spend,
        throttle=throttle,
        screen=screen,
        audit=audit,
        metrics=metrics,
        replays=replays,
        store=store,
        links=WebLinks(WEB_ORIGIN),
        clock=clock,
    )
    return World(
        runtime,
        brand,
        screen,
        videos,
        creation,
        knowledge,
        memory,
        publishing,
        studio,
        spend,
        throttle,
        audit,
        metrics,
        store,
        replays,
        clock,
        account,
    )
