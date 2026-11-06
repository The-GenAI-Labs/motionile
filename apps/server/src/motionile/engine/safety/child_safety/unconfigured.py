import hashlib
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Final

from motionile.engine.safety.types import ChildSafetyResult, ScanContext

PROVIDER_NAME_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


def system_now() -> datetime:
    return datetime.now(UTC)


class UnconfiguredChildSafetyScanner:
    def __init__(self, name: str = "none", *, now: Callable[[], datetime] = system_now) -> None:
        if PROVIDER_NAME_PATTERN.fullmatch(name) is None:
            raise ValueError("a child-safety provider name is a lowercase identifier")
        self._name = name
        self._now = now

    @property
    def name(self) -> str:
        return self._name

    async def scan_image(self, data: bytes, media_type: str, context: ScanContext) -> ChildSafetyResult:  # noqa: ARG002
        return ChildSafetyResult.unavailable(self._name, hashlib.sha256(data).hexdigest(), self._now())
