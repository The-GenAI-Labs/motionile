from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from typing import Final, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.ports import SkillSummary
from motionile.engine.ai.skills.ports import PinnedSkill
from motionile.modules.skills import PinValidation, ResolvedPin, UserSkillCandidate, validate_pins

UNLIMITED_BUDGET: Final = 10_000_000

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type Validator = Callable[[AsyncSession, UUID, Sequence[UUID], int], Awaitable[PinValidation]]


class UserCandidates(Protocol):
    async def by_ids(self, user_id: UUID, ids: Sequence[UUID]) -> list[UserSkillCandidate]: ...


class SystemSummaries(Protocol):
    async def by_slugs(self, slugs: Sequence[str]) -> list[SkillSummary]: ...


class PinnedSkillResolver:
    def __init__(
        self,
        transaction: Transaction,
        users: UserCandidates,
        system: SystemSummaries,
        validator: Validator = validate_pins,
    ) -> None:
        self._transaction = transaction
        self._users = users
        self._system = system
        self._validator = validator

    async def resolve(self, user_id: UUID, skill_ids: Sequence[UUID]) -> Sequence[PinnedSkill]:
        usable: list[ResolvedPin] = []
        async with self._transaction() as session:
            for skill_id in dict.fromkeys(skill_ids):
                checked = await self._validator(session, user_id, [skill_id], UNLIMITED_BUDGET)
                if checked.ok:
                    usable.extend(checked.pins)
        user_ids = [pin.skill_id for pin in usable if pin.is_user]
        users = {item.skill_id: item for item in await self._users.by_ids(user_id, user_ids)} if user_ids else {}
        system_slugs = [pin.slug for pin in usable if not pin.is_user]
        system = {item.slug: item for item in await self._system.by_slugs(system_slugs)} if system_slugs else {}
        resolved: list[PinnedSkill] = []
        for pin in usable:
            found = users.get(pin.skill_id) if pin.is_user else None
            summary = found.summary if found is not None else system.get(pin.slug)
            if summary is None or summary.version_id != pin.version_id:
                continue
            resolved.append(
                PinnedSkill(pin.skill_id, pin.is_user, replace(summary, skill_id=pin.skill_id, is_user=pin.is_user))
            )
        return resolved
