from enum import StrEnum
from typing import Final

AUDIT_TARGET: Final = "skill"
CHECKSUM_PREFIX_LENGTH: Final = 12


class SkillAction(StrEnum):
    CREATED = "skills.created"
    VERSION_ADDED = "skills.version_added"
    RESEEDED = "skills.reseeded"
    USER_CREATED = "skills.user_created"
    USER_VERSION_ADDED = "skills.user_version_added"
    USER_IMPORTED = "skills.user_imported"
    USER_ROLLED_BACK = "skills.user_rolled_back"
    USER_ENABLED = "skills.user_enabled"
    USER_DISABLED = "skills.user_disabled"
    USER_DELETED = "skills.user_deleted"
    VERSION_PASSED = "skills.version_passed"
    VERSION_FLAGGED = "skills.version_flagged"
    VERSION_OVERRIDDEN = "skills.version_overridden"


class EmbeddingStatus(StrEnum):
    READY = "ready"
    STALE = "stale"
    MISSING = "missing"


def checksum_prefix(checksum: bytes) -> str:
    return checksum.hex()[:CHECKSUM_PREFIX_LENGTH]


def embedding_status(stored_model: str | None, expected_model: str) -> EmbeddingStatus:
    if stored_model is None:
        return EmbeddingStatus.MISSING
    return EmbeddingStatus.READY if stored_model == expected_model else EmbeddingStatus.STALE
