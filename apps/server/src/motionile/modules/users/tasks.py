import io
import json
import zipfile
from collections.abc import AsyncIterable
from datetime import datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy import Select, delete, exists, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.resources import Resources, build_resources
from motionile.core.tasks.registry import Queue, defer_after_commit, periodic_task, task
from motionile.modules.notifications import Notification, enqueue_notification, forget_addresses
from motionile.modules.users.consent_repository import ConsentRepository
from motionile.modules.users.events import UserPurged
from motionile.modules.users.exporters import registry
from motionile.modules.users.models import User, UserContact, UserPreference
from motionile.modules.users.purge import purge_registry

logger = structlog.get_logger(__name__)


@task(name="users.export", queue=Queue.DEFAULT)
async def export_user_data(user_id: str) -> None:
    settings = get_settings()
    resources = build_resources(settings, application_name="motionile-user-export")
    try:
        parsed_id = UUID(user_id)
        async with resources.database.transaction() as session:
            data = await registry.export(session, parsed_id)
            contact = await session.scalar(
                select(UserContact)
                .where(
                    UserContact.user_id == parsed_id,
                    UserContact.verified_at.is_not(None),
                    UserContact.is_primary.is_(True),
                )
                .order_by(UserContact.kind)
            )
            if contact is None:
                return
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, value in data.items():
                archive.writestr(f"{name}.json", json.dumps(value, default=str, ensure_ascii=False, indent=2))
        key = f"exports/{user_id}/{resources.clock.now().strftime('%Y%m%dT%H%M%SZ')}.zip"

        async def chunks() -> AsyncIterable[bytes]:
            yield buffer.getvalue()

        await resources.storage.put(key, chunks(), content_type="application/zip")
        link = await resources.storage.presigned_get_url(
            key, expires_in=timedelta(hours=24), download_filename="motionile-data-export.zip"
        )
        async with resources.database.transaction() as session:
            enqueue_notification(
                resources,
                session,
                Notification(
                    destination=str(contact.value),
                    channel="email" if contact.kind == "email" else "whatsapp",
                    template="data_export_ready",
                    link=link,
                ),
            )
    finally:
        await resources.aclose()


def defer_export(session: AsyncSession, user_id: UUID) -> None:
    defer_after_commit(session, export_user_data, user_id=str(user_id))


PURGE_RETENTION = timedelta(days=30)
UNVERIFIED_RETENTION = timedelta(days=7)


def purge_candidates(now: datetime) -> Select[User]:
    has_contacts = exists().where(UserContact.user_id == User.id)
    deleted = (
        (User.status == "deleted")
        & (User.deleted_at <= now - PURGE_RETENTION)
        & or_(User.name.is_not(None), User.avatar_storage_key.is_not(None), has_contacts)
    )
    unverified = (User.status == "pending_verification") & (User.created_at <= now - UNVERIFIED_RETENTION)
    return select(User).where(deleted | unverified).order_by(User.id).with_for_update(skip_locked=True)


async def anonymize(session: AsyncSession, user: User) -> None:
    user.name = None
    user.avatar_storage_key = None
    await session.execute(delete(UserContact).where(UserContact.user_id == user.id))
    await session.execute(delete(UserPreference).where(UserPreference.user_id == user.id))
    await ConsentRepository(session).purge(user.id)
    await session.flush()


async def delete_or_anonymize(session: AsyncSession, user: User) -> bool:
    try:
        async with session.begin_nested():
            await session.delete(user)
            await session.flush()
    except IntegrityError:
        await session.refresh(user)
        await anonymize(session, user)
        return False
    return True


async def finish_purge(session: AsyncSession, user: User, *, held: bool) -> bool:
    if held:
        logger.info("users.purge_held", user_id=str(user.id))
        await anonymize(session, user)
        return False
    return await delete_or_anonymize(session, user)


async def purge_user(resources: Resources, session: AsyncSession, user: User) -> bool:
    held = await purge_registry.held(session, user.id, resources.clock.now())
    await resources.storage.delete_prefix(f"avatars/{user.id}/")
    await resources.storage.delete_prefix(f"exports/{user.id}/")
    await purge_registry.run(resources, session, user.id)
    emails = await session.scalars(
        select(UserContact.value).where(UserContact.user_id == user.id, UserContact.kind == "email")
    )
    await forget_addresses(session, [str(email) for email in emails])
    deleted = await finish_purge(session, user, held=held)
    resources.events.publish_after_commit(session, UserPurged(user_id=user.id))
    return deleted


async def purge_expired_users(resources: Resources) -> int:
    async with resources.database.transaction() as session:
        users = list(await session.scalars(purge_candidates(resources.clock.now())))
        for user in users:
            await purge_user(resources, session, user)
    return len(users)


@periodic_task(name="users.purge", queue=Queue.DEFAULT, cron="20 3 * * *")
async def purge_deleted_users() -> None:
    settings = get_settings()
    resources = build_resources(settings, application_name="motionile-user-purge")
    try:
        await purge_expired_users(resources)
    finally:
        await resources.aclose()
