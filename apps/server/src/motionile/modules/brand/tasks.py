from typing import Final
from uuid import UUID

import structlog
from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.core.tasks.registry import Queue, defer_after_commit, task
from motionile.engine.audio.providers.base import ProviderError, ProviderNotFoundError
from motionile.modules.brand.factory import build_brand_service, build_preview_renderer, build_syncer

RENDER_PREVIEW_TASK: Final = "brand.render_preview"
PREVIEW_PRIORITY: Final = -10

logger = structlog.get_logger(__name__)


@task(name=RENDER_PREVIEW_TASK, queue=Queue.RENDER)
async def render_preview(user_id: str, profile_id: str, preview_id: str) -> None:
    resources = build_resources(get_settings(), application_name="motionile-brand-preview")
    try:
        brand = build_brand_service(resources, defer_sync, defer_archive)
        await build_preview_renderer(resources, brand).render(UUID(user_id), UUID(profile_id), UUID(preview_id))
    finally:
        await resources.aclose()


async def defer_preview(user_id: UUID, profile_id: UUID, preview_id: UUID) -> None:
    try:
        await render_preview.configure(
            queueing_lock=f"brand.preview:{preview_id}", priority=PREVIEW_PRIORITY
        ).defer_async(user_id=str(user_id), profile_id=str(profile_id), preview_id=str(preview_id))
    except AlreadyEnqueued:
        logger.info("brand.preview_already_queued", preview_id=str(preview_id))


@task(name="brand.sync_pronunciations", queue=Queue.DEFAULT)
async def sync_pronunciations(user_id: str, profile_id: str) -> None:
    resources = build_resources(get_settings(), application_name="motionile-brand-pronunciations")
    try:
        outcome = await build_syncer(resources).sync(UUID(user_id), UUID(profile_id))
        logger.info("brand.pronunciations_synced", outcome=outcome.value, profile_id=profile_id)
    finally:
        await resources.aclose()


@task(name="brand.archive_pronunciation_dictionary", queue=Queue.DEFAULT)
async def archive_pronunciation_dictionary(dictionary_id: str) -> None:
    resources = build_resources(get_settings(), application_name="motionile-brand-pronunciations")
    try:
        await build_syncer(resources).archive(dictionary_id)
    except ProviderNotFoundError:
        logger.info("brand.pronunciation_dictionary_already_gone")
    except ProviderError as error:
        if error.retryable:
            raise
        logger.warning("brand.pronunciation_dictionary_archive_failed", code=error.code)
    finally:
        await resources.aclose()


def defer_sync(session: AsyncSession, user_id: UUID, profile_id: UUID) -> None:
    defer_after_commit(
        session,
        sync_pronunciations,
        lock=f"brand.pronunciations:{profile_id}",
        user_id=str(user_id),
        profile_id=str(profile_id),
    )


def defer_archive(session: AsyncSession, dictionary_id: str) -> None:
    defer_after_commit(
        session,
        archive_pronunciation_dictionary,
        lock=f"brand.dictionary:{dictionary_id}",
        dictionary_id=dictionary_id,
    )
