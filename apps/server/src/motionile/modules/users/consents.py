from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.errors import ConflictError
from motionile.core.ids import new_id
from motionile.core.redis import RedisStore
from motionile.modules.audit import AuditContext
from motionile.modules.platform import PlatformService
from motionile.modules.users.consent_repository import ConsentRepository
from motionile.modules.users.models import UserConsent
from motionile.modules.users.schemas import ConsentAcceptRequest, ConsentRecordView, ConsentStatusResponse

type ConsentContext = Literal["registration", "oauth_registration", "reacceptance"]
type ConsentDocument = Literal["terms", "privacy"]

TERMS_SETTING: Final = "legal.terms_version"
PRIVACY_SETTING: Final = "legal.privacy_version"
USER_AGENT_LIMIT: Final = 512


@dataclass(frozen=True, slots=True)
class ConsentVersions:
    terms: str
    privacy: str

    def by_document(self) -> dict[ConsentDocument, str]:
        return {"terms": self.terms, "privacy": self.privacy}


@dataclass(frozen=True, slots=True)
class ConsentOrigin:
    ip: str | None = None
    user_agent: str | None = None

    @classmethod
    def from_audit(cls, context: AuditContext) -> "ConsentOrigin":
        return cls(str(context.ip) if context.ip is not None else None, context.user_agent)


class ConsentVersionOutdatedError(ConflictError):
    default_code = "consent_version_outdated"
    title = "The terms or privacy policy changed"

    def __init__(self, current: ConsentVersions) -> None:
        super().__init__(
            "Reload the page and accept the current terms of service and privacy policy.",
            extensions={"currentTermsVersion": current.terms, "currentPrivacyVersion": current.privacy},
        )


class ConsentStore(Protocol):
    async def latest_versions(self, user_id: UUID) -> dict[str, str]: ...

    async def history(self, user_id: UUID) -> list[UserConsent]: ...

    async def add(self, consents: Sequence[UserConsent]) -> None: ...


type VersionReader = Callable[[], Awaitable[ConsentVersions]]


def platform_versions(session: AsyncSession, redis: RedisStore) -> VersionReader:
    async def read() -> ConsentVersions:
        platform = PlatformService(session, redis)
        terms = await platform.setting_value(TERMS_SETTING)
        privacy = await platform.setting_value(PRIVACY_SETTING)
        if not isinstance(terms, str) or not isinstance(privacy, str):
            raise TypeError("legal versions must be strings")
        return ConsentVersions(terms, privacy)

    return read


class ConsentService:
    def __init__(self, store: ConsentStore, versions: VersionReader, clock: Clock) -> None:
        self._store = store
        self._versions = versions
        self._clock = clock

    async def current(self) -> ConsentVersions:
        return await self._versions()

    async def require_current(self, terms_version: str | None, privacy_version: str | None) -> ConsentVersions:
        current = await self.current()
        if terms_version != current.terms or privacy_version != current.privacy:
            raise ConsentVersionOutdatedError(current)
        return current

    async def required(self, user_id: UUID) -> bool:
        current = await self.current()
        accepted = await self._store.latest_versions(user_id)
        return any(accepted.get(document) != version for document, version in current.by_document().items())

    async def record(
        self,
        user_id: UUID,
        accepted: ConsentVersions,
        context: ConsentContext,
        origin: ConsentOrigin,
    ) -> int:
        latest = await self._store.latest_versions(user_id)
        now = self._clock.now()
        rows = [
            UserConsent(
                id=new_id(),
                user_id=user_id,
                document=document,
                version=version,
                accepted_at=now,
                ip=origin.ip,
                user_agent=origin.user_agent[:USER_AGENT_LIMIT] if origin.user_agent else None,
                context=context,
                created_at=now,
            )
            for document, version in accepted.by_document().items()
            if latest.get(document) != version
        ]
        if rows:
            await self._store.add(rows)
        return len(rows)

    async def accept(self, user_id: UUID, request: ConsentAcceptRequest, origin: ConsentOrigin) -> int:
        current = await self.require_current(request.terms_version, request.privacy_version)
        return await self.record(user_id, current, "reacceptance", origin)

    async def status(self, user_id: UUID) -> ConsentStatusResponse:
        current = await self.current()
        history = await self._store.history(user_id)
        latest: dict[str, str] = {}
        for row in history:
            latest.setdefault(row.document, row.version)
        return ConsentStatusResponse(
            required=any(latest.get(document) != version for document, version in current.by_document().items()),
            terms_version=current.terms,
            privacy_version=current.privacy,
            accepted=[ConsentRecordView.model_validate(row) for row in history],
        )


def consent_service_for(session: AsyncSession, redis: RedisStore, clock: Clock) -> ConsentService:
    return ConsentService(ConsentRepository(session), platform_versions(session, redis), clock)
