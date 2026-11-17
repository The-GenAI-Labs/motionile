from datetime import timedelta
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.alerts import raise_alert
from motionile.core.clock import Clock
from motionile.core.redis import RedisStore
from motionile.core.resources import Resources
from motionile.engine.ai.job_options import JobStatus
from motionile.engine.ffmpeg import FfmpegTools, MediaProbe, probe_bytes
from motionile.engine.safety import ImageSubject, SubjectType, TextSubject
from motionile.modules.credits import (
    CreditsService,
    InsufficientCreditsError,
    ReservationAlreadyActiveError,
    ReserveCommand,
    UsageEntry,
    record_usage,
)
from motionile.modules.generation import JobNotFoundError, generation_service_for
from motionile.modules.integrations import integrations_service_for
from motionile.modules.media import media_service_for
from motionile.modules.safety import check_text_or_raise, screen_upload_or_raise
from motionile.modules.studio.asset_service import ImportableVideo, not_importable
from motionile.modules.studio.domain import utc_day_start
from motionile.modules.studio.exceptions import StudioDailyAssetLimitError, StudioJobNotFoundError

UNTYPED_MEDIA: Final = "application/octet-stream"
FRAME_MEDIA: Final = "image/jpeg"
MAX_JOB_LABEL_CHARS: Final = 120
LATE_CHARGE_TTL: Final = timedelta(minutes=10)
UNCOLLECTED_ALERT: Final = "studio.credits_uncollected"
ASSET_QUOTA_NAMESPACE: Final = "studio.asset_starts"
ASSET_QUOTA_TTL: Final = timedelta(hours=26)

logger = structlog.get_logger(__name__)


class SafetyTextScreen:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def screen(self, user_id: UUID, text: str) -> None:
        await check_text_or_raise(self._resources, TextSubject(SubjectType.ON_SCREEN_TEXT, text, user_id))


class SafetyInstructionScreen:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def screen(self, user_id: UUID, text: str) -> None:
        await check_text_or_raise(self._resources, TextSubject(SubjectType.REVISION_INSTRUCTION, text, user_id))


class SafetyUploadScanner:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def scan(self, user_id: UUID, data: bytes) -> None:
        subject = ImageSubject(SubjectType.RENDER_UPLOAD, user_id)
        await screen_upload_or_raise(self._resources, subject, data, UNTYPED_MEDIA, is_image=False)


class SafetyFrameScreen:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def screen(self, user_id: UUID, asset_id: UUID, frame: bytes) -> None:
        subject = ImageSubject(SubjectType.SCENE_IMAGE, user_id, subject_id=asset_id)
        await screen_upload_or_raise(self._resources, subject, frame, FRAME_MEDIA, is_image=True)


class FfprobeProber:
    def __init__(self, tools: FfmpegTools) -> None:
        self._tools = tools

    async def probe(self, data: bytes) -> MediaProbe:
        return await probe_bytes(self._tools, data)


class GenerationJobVideos:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def importable(
        self, session: AsyncSession, user_id: UUID, job_id: UUID, aspect: str | None, fallback: str
    ) -> ImportableVideo:
        try:
            job = await generation_service_for(self._resources).get(session, user_id, job_id)
        except JobNotFoundError:
            raise StudioJobNotFoundError from None
        if job.status is not JobStatus.COMPLETED or job.render_id is None:
            raise not_importable("Only completed videos can be imported.")
        files = await media_service_for(self._resources).rendition_files(session, user_id, job.render_id)
        aspects = [file.aspect.value for file in files]
        if not aspects:
            raise not_importable("The video has no finished rendition.")
        chosen = aspect if aspect is not None else (fallback if fallback in aspects else aspects[0])
        if chosen not in aspects:
            raise not_importable(f"The video has no {chosen} rendition.")
        disclosure = job.ai_disclosure.value if job.ai_disclosure is not None else None
        return ImportableVideo(job.id, job.query[:MAX_JOB_LABEL_CHARS], chosen, disclosure)

    async def rendition_key(self, session: AsyncSession, user_id: UUID, job_id: UUID, aspect: str) -> str | None:
        try:
            job = await generation_service_for(self._resources).get(session, user_id, job_id)
        except JobNotFoundError:
            return None
        if job.render_id is None:
            return None
        files = await media_service_for(self._resources).rendition_files(session, user_id, job.render_id)
        return next((file.storage_key for file in files if file.aspect.value == aspect), None)


class LedgerCredits:
    def __init__(self, service: CreditsService) -> None:
        self._service = service

    async def reserve(  # noqa: PLR0913, PLR0917
        self, session: AsyncSession, user_id: UUID, amount: int, ref_type: str, ref_id: UUID, ttl: timedelta
    ) -> None:
        if amount <= 0:
            return
        await self._service.reserve(
            session,
            ReserveCommand(
                user_id=user_id,
                amount=amount,
                ref_type=ref_type,
                ref_id=ref_id,
                key=f"{ref_type}:{ref_id}:reserve",
                ttl=ttl,
            ),
        )

    async def commit(self, session: AsyncSession, user_id: UUID, ref_type: str, ref_id: UUID, amount: int) -> int:
        reservation = await self._service.active_reservation(session, user_id, ref_type, ref_id)
        if reservation is None:
            return await self._charge_late(session, user_id, ref_type, ref_id, amount)
        charge = min(amount, reservation.amount)
        result = await self._service.commit(session, reservation.id, charge, f"{ref_type}:{ref_id}:commit")
        return result.charged

    async def release(self, session: AsyncSession, user_id: UUID, ref_type: str, ref_id: UUID) -> None:
        reservation = await self._service.active_reservation(session, user_id, ref_type, ref_id)
        if reservation is not None:
            await self._service.release(session, reservation.id, f"{ref_type}:{ref_id}:release")

    async def _charge_late(self, session: AsyncSession, user_id: UUID, ref_type: str, ref_id: UUID, amount: int) -> int:
        if amount <= 0:
            return 0
        command = ReserveCommand(
            user_id=user_id,
            amount=amount,
            ref_type=ref_type,
            ref_id=ref_id,
            key=f"{ref_type}:{ref_id}:late",
            ttl=LATE_CHARGE_TTL,
        )
        try:
            await self._service.reserve(session, command)
        except ReservationAlreadyActiveError:
            logger.info("studio.late_charge_reuses_reservation", reference_type=ref_type, reference_id=str(ref_id))
        except InsufficientCreditsError:
            raise_alert(UNCOLLECTED_ALERT, reference_type=ref_type, reference_id=str(ref_id), amount=amount)
            return 0
        reservation = await self._service.active_reservation(session, user_id, ref_type, ref_id)
        if reservation is None:
            return 0
        charge = min(amount, reservation.amount)
        result = await self._service.commit(session, reservation.id, charge, f"{ref_type}:{ref_id}:commit")
        logger.warning("studio.late_charge", reference_type=ref_type, reference_id=str(ref_id), credits=result.charged)
        return result.charged


class CreditsUsageRecorder:
    async def record(self, session: AsyncSession, entry: UsageEntry) -> None:
        await record_usage(session, entry)


class RedisAssetQuota:
    def __init__(self, store: RedisStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    async def take(self, user_id: UUID, limit: int) -> None:
        day = utc_day_start(self._clock.now()).strftime("%Y%m%d")
        started = await self._store.increment(
            self._store.keys.key(ASSET_QUOTA_NAMESPACE, user_id, day), ttl=ASSET_QUOTA_TTL
        )
        if started > limit:
            raise StudioDailyAssetLimitError(extensions={"limit": limit})


class IntegrationsSettlement:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def settle(
        self, session: AsyncSession, reference_type: str, reference_id: UUID, *, charged: int | None, released: bool
    ) -> None:
        await integrations_service_for(self._resources).settle_spend(
            session, reference_type=reference_type, reference_id=reference_id, charged=charged, released=released
        )


class MediaUrls:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def signed_url(self, key: str, ttl: timedelta, *, owner_user_id: UUID | None = None) -> str:
        return await media_service_for(self._resources).signed_url(key, ttl, owner_user_id=owner_user_id)
