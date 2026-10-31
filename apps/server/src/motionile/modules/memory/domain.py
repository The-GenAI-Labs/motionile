from enum import StrEnum
from typing import Final


class MemoryKind(StrEnum):
    PREFERENCE = "preference"
    FACT = "fact"
    EPISODIC = "episodic"


class MemoryStatus(StrEnum):
    PROPOSED = "proposed"
    ACTIVE = "active"
    REJECTED = "rejected"


class MemorySource(StrEnum):
    USER = "user"
    JOB = "job"
    FEEDBACK = "feedback"
    IMPORT = "import"


LIVE_STATUSES: Final = (MemoryStatus.ACTIVE.value, MemoryStatus.PROPOSED.value)
EDITABLE_STATUSES: Final = LIVE_STATUSES
MAX_CONTENT_CHARS: Final = 500
MIN_FEEDBACK_CHARS: Final = 12
