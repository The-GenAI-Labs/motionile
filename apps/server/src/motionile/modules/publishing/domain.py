from collections import Counter
from collections.abc import Iterable, Mapping
from enum import StrEnum


class Platform(StrEnum):
    YOUTUBE = "youtube"
    BLOGGER = "blogger"
    LINKEDIN = "linkedin"
    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    THREADS = "threads"
    X = "x"
    TIKTOK = "tiktok"
    DEVTO = "devto"
    HASHNODE = "hashnode"
    WORDPRESS = "wordpress"
    GHOST = "ghost"

    @property
    def kind(self) -> "ConnectionKind":
        return ConnectionKind.API_KEY if self in API_KEY_PLATFORMS else ConnectionKind.OAUTH

    @property
    def content_kind(self) -> "ContentKind":
        return ContentKind.ARTICLE if self in ARTICLE_PLATFORMS else ContentKind.VIDEO

    @property
    def flag_key(self) -> str:
        return f"publishing.{self.value}"


class ConnectionKind(StrEnum):
    OAUTH = "oauth"
    API_KEY = "api_key"


class ContentKind(StrEnum):
    VIDEO = "video"
    ARTICLE = "article"


class CountingMethod(StrEnum):
    CHARACTERS = "characters"
    UTF16 = "utf16"
    GRAPHEMES = "graphemes"
    BYTES = "bytes"
    X_WEIGHTED = "x_weighted"


class AccountStatus(StrEnum):
    ACTIVE = "active"
    EXPIRED = "expired"
    REVOKED = "revoked"
    ERROR = "error"
    DISCONNECTED = "disconnected"


class PublicationStatus(StrEnum):
    DRAFT = "draft"
    SCHEDULED = "scheduled"
    PUBLISHING = "publishing"
    COMPLETED = "completed"
    PARTIALLY_FAILED = "partially_failed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TargetStatus(StrEnum):
    PENDING = "pending"
    UPLOADING = "uploading"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    UNKNOWN = "unknown"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TargetResolution(StrEnum):
    FETCH_STATUS = "fetch_status"
    USER_MARKED_PUBLISHED = "user_marked_published"
    USER_RETRIED = "user_retried"


OAUTH_PLATFORMS: frozenset[Platform] = frozenset(
    {
        Platform.YOUTUBE,
        Platform.BLOGGER,
        Platform.LINKEDIN,
        Platform.INSTAGRAM,
        Platform.FACEBOOK,
        Platform.THREADS,
        Platform.X,
        Platform.TIKTOK,
    }
)
API_KEY_PLATFORMS: frozenset[Platform] = frozenset(
    {Platform.DEVTO, Platform.HASHNODE, Platform.WORDPRESS, Platform.GHOST}
)
ARTICLE_PLATFORMS: frozenset[Platform] = frozenset(
    {Platform.BLOGGER, Platform.DEVTO, Platform.HASHNODE, Platform.WORDPRESS, Platform.GHOST}
)
PULL_URL_PLATFORMS: frozenset[Platform] = frozenset(
    {Platform.INSTAGRAM, Platform.THREADS, Platform.FACEBOOK, Platform.TIKTOK}
)
EMBEDDABLE_VIDEO_PLATFORMS: frozenset[Platform] = frozenset({Platform.YOUTUBE})
DEFAULT_EMBED_PLATFORM = Platform.YOUTUBE
TARGET_CREDIT_REF_TYPE = "publication_target"
MAX_AUTO_RECONCILES = 2
PLATFORM_FLAG_PREFIX = "publishing."
GLOBAL_PUBLISHING_FLAG = "publishing.enabled"
RECONNECT_STATUSES: frozenset[AccountStatus] = frozenset(
    {AccountStatus.EXPIRED, AccountStatus.REVOKED, AccountStatus.ERROR}
)
LIVE_ACCOUNT_STATUSES: frozenset[AccountStatus] = frozenset({AccountStatus.ACTIVE, *RECONNECT_STATUSES})

IN_FLIGHT_TARGET_STATUSES: frozenset[TargetStatus] = frozenset(
    {TargetStatus.PENDING, TargetStatus.UPLOADING, TargetStatus.PUBLISHING}
)
SETTLED_TARGET_STATUSES: frozenset[TargetStatus] = frozenset(set(TargetStatus) - IN_FLIGHT_TARGET_STATUSES)
FINAL_PUBLICATION_STATUSES: frozenset[PublicationStatus] = frozenset(
    {PublicationStatus.COMPLETED, PublicationStatus.PARTIALLY_FAILED, PublicationStatus.FAILED}
)

PUBLICATION_TRANSITIONS: Mapping[PublicationStatus, frozenset[PublicationStatus]] = {
    PublicationStatus.DRAFT: frozenset(
        {PublicationStatus.SCHEDULED, PublicationStatus.PUBLISHING, PublicationStatus.CANCELLED}
    ),
    PublicationStatus.SCHEDULED: frozenset(
        {PublicationStatus.DRAFT, PublicationStatus.PUBLISHING, PublicationStatus.CANCELLED}
    ),
    PublicationStatus.PUBLISHING: FINAL_PUBLICATION_STATUSES,
    PublicationStatus.PARTIALLY_FAILED: frozenset(
        {PublicationStatus.PUBLISHING, PublicationStatus.COMPLETED, PublicationStatus.FAILED}
    ),
    PublicationStatus.FAILED: frozenset(
        {PublicationStatus.PUBLISHING, PublicationStatus.COMPLETED, PublicationStatus.PARTIALLY_FAILED}
    ),
    PublicationStatus.COMPLETED: frozenset(),
    PublicationStatus.CANCELLED: frozenset(),
}

TARGET_TRANSITIONS: Mapping[TargetStatus, frozenset[TargetStatus]] = {
    TargetStatus.PENDING: frozenset({TargetStatus.UPLOADING, TargetStatus.FAILED, TargetStatus.CANCELLED}),
    TargetStatus.UPLOADING: frozenset({TargetStatus.PUBLISHING, TargetStatus.PENDING, TargetStatus.FAILED}),
    TargetStatus.PUBLISHING: frozenset(
        {TargetStatus.PUBLISHED, TargetStatus.UNKNOWN, TargetStatus.FAILED, TargetStatus.PENDING}
    ),
    TargetStatus.UNKNOWN: frozenset({TargetStatus.PUBLISHED, TargetStatus.FAILED, TargetStatus.PENDING}),
    TargetStatus.FAILED: frozenset({TargetStatus.PENDING}),
    TargetStatus.PUBLISHED: frozenset(),
    TargetStatus.CANCELLED: frozenset(),
}


class InvalidTransitionError(Exception):
    def __init__(self, machine: str, current: str, target: str) -> None:
        super().__init__(f"{machine} cannot move from {current} to {target}")
        self.machine = machine
        self.current = current
        self.target = target


def can_move_publication(current: PublicationStatus, target: PublicationStatus) -> bool:
    return target in PUBLICATION_TRANSITIONS[current]


def require_publication_transition(current: PublicationStatus, target: PublicationStatus) -> None:
    if not can_move_publication(current, target):
        raise InvalidTransitionError("publications.status", current.value, target.value)


def can_move_target(current: TargetStatus, target: TargetStatus) -> bool:
    return target in TARGET_TRANSITIONS[current]


def require_target_transition(current: TargetStatus, target: TargetStatus) -> None:
    if not can_move_target(current, target):
        raise InvalidTransitionError("publication_targets.status", current.value, target.value)


def derive_publication_status(statuses: Iterable[TargetStatus]) -> PublicationStatus:
    counts = Counter(statuses)
    if not counts:
        raise ValueError("a publication needs at least one target")
    if any(counts[status] for status in IN_FLIGHT_TARGET_STATUSES):
        return PublicationStatus.PUBLISHING
    planned = sum(counts.values()) - counts[TargetStatus.CANCELLED]
    if planned == 0:
        return PublicationStatus.CANCELLED
    published = counts[TargetStatus.PUBLISHED]
    if published == planned:
        return PublicationStatus.COMPLETED
    if published == 0:
        return PublicationStatus.FAILED
    return PublicationStatus.PARTIALLY_FAILED
