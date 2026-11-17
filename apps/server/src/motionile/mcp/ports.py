from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.mcp.models.account import CreateQuoteRequest, CustomQuoteRequest, Quote, ReviseQuoteRequest, VoiceList
from motionile.mcp.models.account import Wallet as WalletSnapshot
from motionile.mcp.models.brand import BrandProfileList
from motionile.mcp.models.catalog import CategoryTree, TopicDetail, TopicSummary
from motionile.mcp.models.creation import (
    ApproveStoryboardInput,
    CreateVideoInput,
    RegenerateStoryboardInput,
    RenderCustomVideoInput,
    ReviseVideoInput,
    ScenesReport,
    StoryboardDetail,
    StoryboardReport,
    UpdateStoryboardInput,
    ValidateScenesInput,
    ValidateStoryboardInput,
    VideoJob,
)
from motionile.mcp.models.knowledge import SourceItem, SourceList
from motionile.mcp.models.memory import MemoryItem, MemoryList
from motionile.mcp.models.publishing import (
    AccountList,
    DraftPublicationInput,
    PublicationDraft,
    PublicationStatusView,
    PublishPlan,
    PublishResult,
)
from motionile.mcp.models.skills import AuthoringGuide, FormatList, SkillDocument, SkillList, StyleItem
from motionile.mcp.models.studio import (
    EditStudioProjectInput,
    EditStudioProjectResult,
    ExportStudioProjectInput,
    StudioExportResult,
    StudioProjectDetail,
    StudioProjectList,
)
from motionile.mcp.models.videos import ShareLink, VideoBrief, VideoDetail, VideoList, VideoState
from motionile.mcp.principal import McpPrincipal

type ReservationHook = Callable[[AsyncSession, UUID, int], Awaitable[None]]
type GenerationQuote = CreateQuoteRequest | CustomQuoteRequest | ReviseQuoteRequest


class Authenticator(Protocol):
    async def authenticate(self, token: str) -> McpPrincipal: ...


class SpendLedger(Protocol):
    async def remaining(self, principal: McpPrincipal) -> int | None: ...

    async def reserve(  # noqa: PLR0913
        self,
        session: AsyncSession,
        principal: McpPrincipal,
        *,
        tool: str,
        reference_type: str,
        reference_id: UUID,
        amount: int,
    ) -> None: ...


class Throttle(Protocol):
    async def retry_after(self, policy: str, principal: McpPrincipal) -> int | None: ...


class AuditSink(Protocol):
    async def record(
        self, principal: McpPrincipal, action: str, target: tuple[str, str] | None, metadata: dict[str, str | int]
    ) -> None: ...


class TextScreen(Protocol):
    async def screen(self, principal: McpPrincipal, texts: Sequence[str]) -> None: ...


class MetricsSink(Protocol):
    def tool_call(self, tool: str, outcome: str) -> None: ...


class ListenLimitReachedError(Exception):
    pass


class ListenLeaseLostError(Exception):
    pass


class ListenLease(Protocol):
    @property
    def renew_every_seconds(self) -> float: ...

    @property
    def max_seconds(self) -> float: ...

    async def renew(self) -> None: ...

    async def release(self) -> None: ...


class ListenSlots(Protocol):
    async def acquire(self, user_id: UUID) -> ListenLease: ...


class KeyValue(Protocol):
    async def put(self, key: str, value: bytes, ttl: timedelta) -> None: ...

    async def get(self, key: str) -> bytes | None: ...

    async def take(self, key: str) -> bytes | None: ...

    async def claim(self, key: str, ttl: timedelta) -> bool: ...


@dataclass(frozen=True)
class StoredResult:
    body: dict[str, object]


@dataclass(frozen=True)
class ReplayClaim:
    record_id: UUID


class ReplayStore(Protocol):
    async def lookup(self, user_id: UUID, scope: str, key: str, fingerprint: bytes) -> StoredResult | None: ...

    async def claim(self, user_id: UUID, scope: str, key: str, fingerprint: bytes) -> ReplayClaim | StoredResult: ...

    async def complete(self, claim: ReplayClaim, body: dict[str, object]) -> None: ...

    async def release(self, claim: ReplayClaim) -> None: ...


class CatalogPort(Protocol):
    async def tree(self) -> CategoryTree: ...

    async def search(self, query: str, limit: int) -> list[TopicSummary]: ...

    async def topic(self, category: str, subcategory: str, topic: str) -> TopicDetail: ...


class SkillsPort(Protocol):
    async def styles(self, user_id: UUID) -> list[StyleItem]: ...

    async def skills(self, user_id: UUID, layer: str | None, cursor: str | None, limit: int) -> SkillList: ...

    async def skill(self, user_id: UUID, slug: str) -> SkillDocument: ...

    async def formats(self) -> FormatList: ...

    def authoring_guide(self) -> AuthoringGuide: ...


class BrandPort(Protocol):
    async def profiles(self, user_id: UUID, cursor: str | None, limit: int) -> BrandProfileList: ...


class AccountPort(Protocol):
    async def voices(
        self, user_id: UUID, language: str | None, kind: str | None, cursor: str | None, limit: int
    ) -> VoiceList: ...

    async def wallet(self, user_id: UUID) -> WalletSnapshot: ...

    async def quote(self, user_id: UUID, request: GenerationQuote) -> Quote: ...


class VideosPort(Protocol):
    async def page(self, user_id: UUID, status: str | None, cursor: str | None, limit: int) -> VideoList: ...

    async def get(self, user_id: UUID, video_id: UUID) -> VideoDetail: ...

    async def brief(self, user_id: UUID, video_id: UUID) -> VideoBrief: ...

    async def cancel(self, principal: McpPrincipal, video_id: UUID) -> VideoState: ...

    async def delete(self, principal: McpPrincipal, video_id: UUID) -> None: ...

    async def share(self, user_id: UUID, video_id: UUID, aspect: str | None, allow_indexing: bool) -> ShareLink: ...

    async def revoke_share(self, user_id: UUID, video_id: UUID) -> int: ...

    async def owns(self, user_id: UUID, video_id: UUID) -> bool: ...

    async def video_of_render(self, render_id: UUID) -> UUID | None: ...


class CreationPort(Protocol):
    async def create(
        self, principal: McpPrincipal, request: CreateVideoInput, *, on_reserved: ReservationHook
    ) -> VideoJob: ...

    async def revise(
        self, principal: McpPrincipal, request: ReviseVideoInput, *, on_reserved: ReservationHook
    ) -> VideoJob: ...

    async def render_custom(
        self, principal: McpPrincipal, request: RenderCustomVideoInput, *, on_reserved: ReservationHook
    ) -> VideoJob: ...

    async def storyboard(self, user_id: UUID, video_id: UUID) -> StoryboardDetail: ...

    async def update_storyboard(self, user_id: UUID, request: UpdateStoryboardInput) -> StoryboardDetail: ...

    async def regenerate_storyboard(self, user_id: UUID, request: RegenerateStoryboardInput) -> VideoJob: ...

    async def approve_storyboard(self, user_id: UUID, request: ApproveStoryboardInput) -> VideoJob: ...

    async def validate_storyboard(self, user_id: UUID, request: ValidateStoryboardInput) -> StoryboardReport: ...

    async def validate_scenes(self, user_id: UUID, request: ValidateScenesInput) -> ScenesReport: ...


class KnowledgePort(Protocol):
    async def page(self, user_id: UUID, status: str | None, cursor: str | None, limit: int) -> SourceList: ...

    async def get(self, user_id: UUID, source_id: UUID) -> SourceItem: ...

    async def add_url(self, user_id: UUID, url: str) -> SourceItem: ...


class MemoryPort(Protocol):
    async def active(self, user_id: UUID, kind: str | None, cursor: str | None, limit: int) -> MemoryList: ...

    async def add(self, user_id: UUID, content: str, kind: str, *, proposed: bool) -> MemoryItem: ...


class PublishingPort(Protocol):
    async def accounts(self, user_id: UUID, cursor: str | None, limit: int) -> AccountList: ...

    async def draft(self, principal: McpPrincipal, request: DraftPublicationInput) -> PublicationDraft: ...

    async def plan(self, user_id: UUID, publication_id: UUID) -> PublishPlan: ...

    async def publish(
        self,
        principal: McpPrincipal,
        publication_id: UUID,
        *,
        max_credits: int,
        on_reserved: ReservationHook,
    ) -> PublishResult: ...

    async def get(self, user_id: UUID, publication_id: UUID) -> PublicationStatusView: ...

    async def owns(self, user_id: UUID, publication_id: UUID) -> bool: ...


class StudioPort(Protocol):
    async def projects(self, user_id: UUID, cursor: str | None, limit: int) -> StudioProjectList: ...

    async def project(self, user_id: UUID, project_id: UUID) -> StudioProjectDetail: ...

    async def edit(self, user_id: UUID, args: EditStudioProjectInput) -> EditStudioProjectResult: ...

    async def estimate(self, user_id: UUID, project_id: UUID, resolution: str) -> int: ...

    async def export(
        self, user_id: UUID, args: ExportStudioProjectInput, *, on_reserved: ReservationHook
    ) -> StudioExportResult: ...


@dataclass(frozen=True)
class Backends:
    catalog: CatalogPort
    skills: SkillsPort
    brand: BrandPort
    account: AccountPort
    videos: VideosPort
    creation: CreationPort
    knowledge: KnowledgePort
    memory: MemoryPort
    publishing: PublishingPort
    studio: StudioPort
