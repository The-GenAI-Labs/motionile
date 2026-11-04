from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.credits import CreditsService
from motionile.modules.publishing.models import ConnectedAccount, Publication, PublicationTarget
from motionile.modules.publishing.target_credits import TargetCredits
from motionile.modules.publishing.user_data_repository import SqlUserDataRepository, UserDataStore
from motionile.modules.users import export_registry, purge_registry

HOOK_NAME = "publishing"


class ReservationReleaser(Protocol):
    async def release(self, session: AsyncSession, user_id: UUID, target: PublicationTarget) -> int: ...


def stamp(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def account_record(account: ConnectedAccount) -> dict[str, Any]:
    return {
        "id": str(account.id),
        "platform": account.platform,
        "external_account_id": account.external_account_id,
        "account_type": account.account_type,
        "handle": account.handle,
        "display_name": account.display_name,
        "avatar_url": account.avatar_url,
        "scopes": list(account.scopes),
        "status": account.status,
        "last_validated_at": stamp(account.last_validated_at),
        "disconnected_at": stamp(account.disconnected_at),
        "created_at": account.created_at.isoformat(),
        "updated_at": account.updated_at.isoformat(),
    }


def target_record(target: PublicationTarget) -> dict[str, Any]:
    return {
        "id": str(target.id),
        "account_id": str(target.connected_account_id),
        "platform": target.platform,
        "aspect": target.aspect,
        "rendition_id": str(target.rendition_id) if target.rendition_id is not None else None,
        "title": target.title,
        "caption": target.caption,
        "hashtags": list(target.hashtags),
        "settings": dict(target.settings),
        "article": dict(target.article) if target.article is not None else None,
        "status": target.status,
        "external_post_id": target.external_post_id,
        "external_url": target.external_url,
        "attempts": target.attempts,
        "last_error": target.last_error,
        "last_error_code": target.last_error_code,
        "error_class": target.error_class,
        "resolution": target.resolution,
        "unknown_since": stamp(target.unknown_since),
        "published_at": stamp(target.published_at),
        "credits_reserved": target.credits_reserved,
        "credits_charged": target.credits_charged,
        "created_at": target.created_at.isoformat(),
        "updated_at": target.updated_at.isoformat(),
    }


def publication_record(publication: Publication, targets: list[PublicationTarget]) -> dict[str, Any]:
    return {
        "id": str(publication.id),
        "job_id": str(publication.job_id),
        "master_caption": publication.master_caption,
        "scheduled_at": stamp(publication.scheduled_at),
        "timezone": publication.timezone,
        "status": publication.status,
        "started_at": stamp(publication.started_at),
        "completed_at": stamp(publication.completed_at),
        "cancelled_at": stamp(publication.cancelled_at),
        "created_at": publication.created_at.isoformat(),
        "updated_at": publication.updated_at.isoformat(),
        "targets": [target_record(target) for target in targets],
    }


async def export_publishing(store: UserDataStore, user_id: UUID) -> dict[str, Any]:
    targets_by_publication: dict[UUID, list[PublicationTarget]] = {}
    for target in await store.targets_of(user_id):
        targets_by_publication.setdefault(target.publication_id, []).append(target)
    return {
        "accounts": [account_record(account) for account in await store.accounts_of(user_id)],
        "publications": [
            publication_record(publication, targets_by_publication.get(publication.id, []))
            for publication in await store.publications_of(user_id)
        ],
    }


async def purge_publishing(
    store: UserDataStore, releaser: ReservationReleaser, session: AsyncSession, user_id: UUID
) -> None:
    for target in await store.targets_holding_credits(user_id):
        await releaser.release(session, user_id, target)
    await store.delete_publications(user_id)
    await store.delete_accounts(user_id)


async def export_user_publishing(session: AsyncSession, user_id: UUID) -> object:
    return await export_publishing(SqlUserDataRepository(session), user_id)


async def purge_user_publishing(resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    releaser = TargetCredits(CreditsService(resources.clock, resources.settings.billing), resources.clock)
    await purge_publishing(SqlUserDataRepository(session), releaser, session, user_id)


def register_hooks() -> None:
    purge_registry.register(HOOK_NAME, purge_user_publishing)
    export_registry.register(HOOK_NAME, export_user_publishing)
