from collections.abc import Callable, Sequence
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.safety import ImageSubject, SafetyVerdict, TextSubject
from motionile.modules.safety import verdict_error


class BrandSafety(Protocol):
    async def check_texts(self, subjects: Sequence[TextSubject]) -> list[SafetyVerdict]: ...

    async def screen_upload(
        self, subject: ImageSubject, data: bytes, media_type: str, *, is_image: bool
    ) -> SafetyVerdict: ...


type SafetyFactory = Callable[[AsyncSession], BrandSafety]


def require_allowed(verdicts: Sequence[SafetyVerdict]) -> None:
    for verdict in verdicts:
        error = verdict_error(verdict)
        if error is not None:
            raise error
