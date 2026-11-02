from dataclasses import dataclass
from datetime import timedelta
from typing import Final

import structlog

from motionile.core.clock import Clock
from motionile.core.storage.base import Storage
from motionile.modules.media import skill_version_prefix
from motionile.modules.skills.user_repository import Transaction, UserStoreFactory

RETENTION: Final = timedelta(days=30)
BATCH: Final = 100

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class PurgeDeps:
    transaction: Transaction
    store_factory: UserStoreFactory
    storage: Storage
    clock: Clock


class DeletedSkillPurger:
    def __init__(self, deps: PurgeDeps) -> None:
        self._deps = deps

    async def run(self) -> int:
        threshold = self._deps.clock.now() - RETENTION
        prefixes: list[str] = []
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            targets = await store.purgeable(threshold, BATCH)
            for target in targets:
                await store.hard_delete(target.skill_id)
                prefixes.extend(skill_version_prefix(target.user_id, version_id) for version_id in target.version_ids)
        for prefix in prefixes:
            await self._deps.storage.delete_prefix(prefix)
        logger.info("skills.deleted_purged", skills=len(targets))
        return len(targets)
