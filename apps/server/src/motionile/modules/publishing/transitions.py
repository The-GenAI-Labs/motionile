from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from motionile.modules.publishing.domain import (
    PublicationStatus,
    TargetStatus,
    can_move_publication,
    derive_publication_status,
    require_publication_transition,
    require_target_transition,
)
from motionile.modules.publishing.models import Publication, PublicationTarget
from motionile.modules.publishing.publication_repository import PublicationStore

FINAL_PUBLICATION_VALUES = frozenset(
    {PublicationStatus.COMPLETED, PublicationStatus.PARTIALLY_FAILED, PublicationStatus.FAILED}
)
NOT_STARTED = frozenset({PublicationStatus.DRAFT, PublicationStatus.SCHEDULED, PublicationStatus.CANCELLED})


def publication_values(
    publication: Publication, new: PublicationStatus, now: datetime, extra: Mapping[str, Any]
) -> dict[str, Any]:
    values: dict[str, Any] = {"status": new.value}
    if new is PublicationStatus.PUBLISHING:
        values["completed_at"] = None
        values["started_at"] = publication.started_at or now
    elif new in FINAL_PUBLICATION_VALUES:
        values["completed_at"] = now
    elif new is PublicationStatus.CANCELLED:
        values["cancelled_at"] = now
        values["completed_at"] = None
    values.update(extra)
    return values


async def move_publication(
    store: PublicationStore,
    user_id: UUID,
    publication: Publication,
    new: PublicationStatus,
    now: datetime,
    **extra: Any,
) -> Publication | None:
    current = PublicationStatus(publication.status)
    require_publication_transition(current, new)
    return await store.update_publication(
        user_id, publication.id, {current}, publication_values(publication, new, now, extra)
    )


async def move_target(
    store: PublicationStore, user_id: UUID, target: PublicationTarget, new: TargetStatus, **values: Any
) -> PublicationTarget | None:
    current = TargetStatus(target.status)
    require_target_transition(current, new)
    return await store.update_target(user_id, target.id, {current}, {**values, "status": new.value})


async def patch_target(
    store: PublicationStore,
    user_id: UUID,
    target: PublicationTarget,
    only_in: Collection[TargetStatus],
    **values: Any,
) -> PublicationTarget | None:
    return await store.update_target(user_id, target.id, only_in, values)


async def settle_publication(
    store: PublicationStore,
    user_id: UUID,
    publication: Publication,
    targets: Sequence[PublicationTarget],
    now: datetime,
) -> Publication:
    current = PublicationStatus(publication.status)
    if current in NOT_STARTED or not targets:
        return publication
    derived = derive_publication_status(TargetStatus(target.status) for target in targets)
    if derived is PublicationStatus.CANCELLED and current is PublicationStatus.PUBLISHING:
        derived = PublicationStatus.FAILED
    if derived is current or not can_move_publication(current, derived):
        return publication
    moved = await move_publication(store, user_id, publication, derived, now)
    return moved or publication
