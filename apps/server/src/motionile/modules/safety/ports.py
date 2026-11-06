from collections.abc import Awaitable, Callable, Iterable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.events import DomainEvent
from motionile.core.pagination import Cursor
from motionile.engine.safety import ChildSafetyScanner, MalwareScanner, Moderator, TextSubject
from motionile.modules.audit import AuditContext, AuditEvent
from motionile.modules.safety.models import ModerationEvent
from motionile.modules.safety.repository import DecisionCount, NewEvent, NewReview, Resolution, ReviewFilter, ReviewRow


class SafetyStore(Protocol):
    async def visible_users(self, ids: Iterable[UUID]) -> set[UUID]: ...

    async def visible_jobs(self, ids: Iterable[UUID]) -> set[UUID]: ...

    async def insert_events(self, events: Sequence[NewEvent]) -> None: ...

    async def insert_review(self, review: NewReview) -> None: ...

    async def review_page(self, filters: ReviewFilter, cursor: Cursor | None, limit: int) -> list[ReviewRow]: ...

    async def review(self, review_id: UUID, *, lock: bool = False) -> ReviewRow | None: ...

    async def resolve(self, review_id: UUID, resolution: Resolution) -> bool: ...

    async def user_history(self, user_id: UUID, limit: int) -> list[ModerationEvent]: ...

    async def user_flagged_count(self, user_id: UUID, since: datetime) -> int: ...

    async def excluded(self, subject_type: str, ids: Iterable[UUID]) -> set[UUID]: ...

    async def check_counts(self, since: datetime) -> list[DecisionCount]: ...

    async def category_counts(self, since: datetime, limit: int) -> list[DecisionCount]: ...

    async def open_reviews(self) -> int: ...

    async def unavailable_events(self, since: datetime) -> int: ...


@dataclass(frozen=True, slots=True)
class ScoredWindows:
    model: str
    scores: tuple[float, ...]


class InjectionRunner(Protocol):
    async def score(self, model_id: str, windows: Sequence[str]) -> ScoredWindows | None: ...


class InjectionJudge(Protocol):
    async def judge(self, subject: TextSubject, text: str) -> bool | None: ...


class EvidenceQuarantine(Protocol):
    async def preserve(self, review_id: UUID, data: bytes, media_sha256: str) -> bool: ...


class AccountSuspender(Protocol):
    async def suspend(self, session: AsyncSession, user_id: UUID) -> bool: ...


@dataclass(frozen=True, slots=True)
class CheckUsage:
    user_id: UUID
    job_id: UUID | None
    provider: str
    model: str | None
    key: str


class UsageSink(Protocol):
    async def record(self, session: AsyncSession, usage: CheckUsage) -> None: ...


@dataclass(frozen=True, slots=True)
class StoredSetting:
    value: object
    version: int


class SafetySettingsStore(Protocol):
    async def values(self, session: AsyncSession, keys: Sequence[str]) -> dict[str, StoredSetting]: ...

    async def update(self, session: AsyncSession, key: str, value: object, version: int, actor_id: UUID) -> int: ...


@dataclass(frozen=True, slots=True)
class SafetyScanners:
    moderator: Moderator
    injection: InjectionRunner
    child_safety: ChildSafetyScanner
    malware: MalwareScanner
    malware_provider: str = "clamav"
    judge: InjectionJudge | None = None


@dataclass(frozen=True, slots=True)
class ProviderInfo:
    moderation: str
    moderation_model: str
    child_safety: str
    child_safety_configured: bool


type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type StoreFactory = Callable[[AsyncSession], SafetyStore]
type Publisher = Callable[[AsyncSession, DomainEvent], None]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[object]]
