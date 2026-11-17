from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
from typing import Final

from motionile.core.errors import ConflictError


class RevisionAuthor(StrEnum):
    USER = "user"
    AGENT = "agent"


class RevisionKind(StrEnum):
    CREATE = "create"
    EDIT = "edit"
    UNDO = "undo"
    REDO = "redo"
    RESTORE = "restore"


class AssetSource(StrEnum):
    UPLOAD = "upload"
    MOTIONILE_JOB = "motionile_job"


class AssetStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class TranscriptStatus(StrEnum):
    NONE = "none"
    PENDING = "pending"
    READY = "ready"
    UNAVAILABLE = "unavailable"
    LIMIT_REACHED = "limit_reached"


class ExportStatus(StrEnum):
    QUEUED = "queued"
    PREPARING = "preparing"
    ENCODING = "encoding"
    SIGNING = "signing"
    STORING = "storing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ExportCheckpoint(StrEnum):
    ENCODED = "encoded"
    SIGNED = "signed"
    STORED = "stored"


class ExportSource(StrEnum):
    WEB = "web"
    MCP = "mcp"


class ExportResolution(StrEnum):
    HD = "720p"
    FULL_HD = "1080p"


TERMINAL_EXPORT_STATUSES: Final = frozenset({ExportStatus.COMPLETED, ExportStatus.FAILED, ExportStatus.CANCELLED})
ACTIVE_EXPORT_STATUSES: Final = frozenset(set(ExportStatus) - TERMINAL_EXPORT_STATUSES)
TERMINAL_ASSET_STATUSES: Final = frozenset({AssetStatus.READY, AssetStatus.FAILED})
EXPORT_TRANSITIONS: Final[Mapping[ExportStatus, frozenset[ExportStatus]]] = {
    ExportStatus.QUEUED: frozenset({ExportStatus.PREPARING, ExportStatus.FAILED, ExportStatus.CANCELLED}),
    ExportStatus.PREPARING: frozenset(
        {ExportStatus.ENCODING, ExportStatus.SIGNING, ExportStatus.STORING, ExportStatus.FAILED, ExportStatus.CANCELLED}
    ),
    ExportStatus.ENCODING: frozenset({ExportStatus.SIGNING, ExportStatus.FAILED, ExportStatus.CANCELLED}),
    ExportStatus.SIGNING: frozenset({ExportStatus.STORING, ExportStatus.FAILED, ExportStatus.CANCELLED}),
    ExportStatus.STORING: frozenset({ExportStatus.COMPLETED, ExportStatus.FAILED}),
    ExportStatus.COMPLETED: frozenset(),
    ExportStatus.FAILED: frozenset(),
    ExportStatus.CANCELLED: frozenset(),
}
EXPORT_PROGRESS: Final[Mapping[ExportStatus, int]] = {
    ExportStatus.QUEUED: 0,
    ExportStatus.PREPARING: 10,
    ExportStatus.ENCODING: 25,
    ExportStatus.SIGNING: 80,
    ExportStatus.STORING: 90,
    ExportStatus.COMPLETED: 100,
    ExportStatus.FAILED: 100,
    ExportStatus.CANCELLED: 100,
}
ASSET_TRANSITIONS: Final[Mapping[AssetStatus, frozenset[AssetStatus]]] = {
    AssetStatus.PENDING: frozenset({AssetStatus.PROCESSING, AssetStatus.FAILED}),
    AssetStatus.PROCESSING: frozenset({AssetStatus.READY, AssetStatus.FAILED}),
    AssetStatus.READY: frozenset(),
    AssetStatus.FAILED: frozenset(),
}
CHARGEABLE_CHECKPOINTS: Final = frozenset({ExportCheckpoint.SIGNED.value, ExportCheckpoint.STORED.value})
EXPORT_REFERENCE: Final = "studio_export"
AGENT_TURN_REFERENCE: Final = "studio_agent_turn"
TRANSCRIPT_USAGE_STAGE: Final = "studio_transcript"
MAX_HISTORY: Final = 100
SNAPSHOT_EVERY: Final = 20


class InvalidExportTransitionError(ConflictError):
    default_code = "studio_export_transition_invalid"
    title = "The export cannot move to that state"


def can_move(current: ExportStatus, target: ExportStatus) -> bool:
    return target in EXPORT_TRANSITIONS[current]


def require_move(current: ExportStatus, target: ExportStatus) -> None:
    if not can_move(current, target):
        raise InvalidExportTransitionError(f"An export cannot move from {current.value} to {target.value}.")


def utc_day_start(at: datetime) -> datetime:
    return at.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def is_terminal(status: ExportStatus) -> bool:
    return status in TERMINAL_EXPORT_STATUSES


def output_exists(status: ExportStatus, checkpoint: str | None) -> bool:
    return status is ExportStatus.STORING or checkpoint in CHARGEABLE_CHECKPOINTS


def can_cancel(status: ExportStatus, checkpoint: str | None) -> bool:
    return status in ACTIVE_EXPORT_STATUSES and not output_exists(status, checkpoint)
