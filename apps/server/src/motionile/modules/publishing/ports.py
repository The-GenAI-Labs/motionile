from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.provenance import AiDisclosure
from motionile.modules.media import Aspect, RenditionFile
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.providers import MediaSource


@dataclass(frozen=True, slots=True)
class PublishableJob:
    id: UUID
    render_id: UUID
    title: str
    duration_ms: int | None
    aspects: tuple[Aspect, ...]
    ai_disclosure: AiDisclosure = AiDisclosure.AI_ASSISTED
    brand_profile_id: UUID | None = None


class JobCatalog(Protocol):
    async def publishable(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> PublishableJob: ...


class RenderOutcome(StrEnum):
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class MediaBundle:
    video: MediaSource | None
    thumbnail: MediaSource | None = None
    subtitles: bytes | None = None


class PublishMedia(Protocol):
    async def renditions(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> list[RenditionFile]: ...

    async def start_aspect_render(
        self, session: AsyncSession, user_id: UUID, render_id: UUID, aspect: Aspect
    ) -> UUID: ...

    async def render_outcome(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> RenderOutcome: ...

    async def bundle(
        self, user_id: UUID, file: RenditionFile, *, pull_ttl: timedelta | None, with_video: bool
    ) -> MediaBundle: ...


class ShareLinks(Protocol):
    async def ensure(self, session: AsyncSession, user_id: UUID, job_id: UUID, *, allow_indexing: bool) -> str: ...


@dataclass(frozen=True, slots=True)
class TargetOutcomeLine:
    platform: Platform
    status: str
    url: str | None


@dataclass(frozen=True, slots=True)
class FinishedSummary:
    publication_id: UUID
    status: str
    lines: tuple[TargetOutcomeLine, ...]


class PublicationNotifier(Protocol):
    async def finished(self, session: AsyncSession, user_id: UUID, summary: FinishedSummary) -> None: ...


class ReconnectNotifier(Protocol):
    async def reconnect(self, session: AsyncSession, user_id: UUID, account_id: UUID, platform: Platform) -> None: ...


@dataclass(frozen=True, slots=True)
class ThrottleLimits:
    per_hour: int
    per_day: int | None
    account_per_day: int | None


@dataclass(frozen=True, slots=True)
class Admission:
    allowed: bool
    wait: timedelta = timedelta(0)


class Throttle(Protocol):
    async def admit(self, platform: Platform, account_id: UUID, limits: ThrottleLimits) -> Admission: ...


class TargetDispatch(Protocol):
    def run(
        self,
        session: AsyncSession,
        user_id: UUID,
        publication_id: UUID,
        target_id: UUID,
        *,
        delay: timedelta | None = None,
    ) -> None: ...

    def reconcile(
        self,
        session: AsyncSession,
        user_id: UUID,
        publication_id: UUID,
        target_id: UUID,
        *,
        delay: timedelta | None = None,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class PublicationMessage:
    type: str
    publication_id: UUID
    publication_status: str
    at: datetime
    target_id: UUID | None = None
    target_status: str | None = None
    platform: str | None = None
    detail: dict[str, str | int | None] = field(default_factory=dict[str, str | int | None])


class PublicationFeed(Protocol):
    def emit(self, session: AsyncSession, message: PublicationMessage) -> None: ...
