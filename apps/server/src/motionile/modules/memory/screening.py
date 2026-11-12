from typing import Literal, Protocol
from uuid import UUID

from motionile.core.resources import Resources
from motionile.engine.safety import UNAVAILABLE_REASON, SubjectType, TextSubject
from motionile.modules.safety import safety_service_for

type MemoryVerdict = Literal["allowed", "held", "blocked", "unavailable"]


class MemoryScreen(Protocol):
    async def screen(self, user_id: UUID, content: str) -> MemoryVerdict: ...


class SafetyMemoryScreen:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def screen(self, user_id: UUID, content: str) -> MemoryVerdict:
        verdict = await safety_service_for(None, self._resources).check_text(
            TextSubject(SubjectType.MEMORY, content, user_id)
        )
        if verdict.allowed:
            return "allowed"
        if verdict.reason_code == UNAVAILABLE_REASON:
            return "unavailable"
        return "held" if verdict.held else "blocked"
