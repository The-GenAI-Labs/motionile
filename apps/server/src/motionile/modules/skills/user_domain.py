from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

USER_VISIBILITY: Final = "private"
SKILL_FILE_NAME: Final = "SKILL.md"
MAX_BODY_CHARACTERS: Final = 20_000
MAX_FILES: Final = 20
MAX_TOTAL_BYTES: Final = 5 * 1024 * 1024
MAX_FILE_BYTES: Final = 1024 * 1024
MAX_NAME_LENGTH: Final = 64
MAX_DESCRIPTION_LENGTH: Final = 1024
MAX_LICENSE_LENGTH: Final = 200
MAX_PATH_LENGTH: Final = 255
MAX_FRONTMATTER_CHARACTERS: Final = 8_000
MAX_TOKENS_LENGTH: Final = 2_000
MAX_IMAGE_PIXELS: Final = 16_777_216
MAX_MARKUP_BYTES: Final = 256 * 1024
MAX_MARKUP_ELEMENTS: Final = 2_000
MAX_MARKUP_DEPTH: Final = 64
MAX_MARKUP_ATTRIBUTES: Final = 64
VALIDATION_CONCURRENCY: Final = 2
VALIDATION_TIMEOUT_SECONDS: Final = 10.0
MAX_REASON_COUNT: Final = 24
MAX_VERSIONS_LISTED: Final = 200
LOAD_CHARACTER_CAP: Final = MAX_BODY_CHARACTERS
PIN_LIMIT: Final = 6
MAX_FORMAT_BODY_CHARACTERS: Final = 6_000
FORMAT_PIN_LIMIT: Final = 1
PENDING_SWEEP_AGE_MINUTES: Final = 5
SCAN_ATTEMPTS: Final = 5


class ScanStatus(StrEnum):
    PENDING = "pending"
    PASSED = "passed"
    FLAGGED = "flagged"


SCAN_TRANSITIONS: Final[Mapping[ScanStatus, frozenset[ScanStatus]]] = MappingProxyType(
    {
        ScanStatus.PENDING: frozenset({ScanStatus.PASSED, ScanStatus.FLAGGED}),
        ScanStatus.FLAGGED: frozenset({ScanStatus.PASSED}),
        ScanStatus.PASSED: frozenset[ScanStatus](),
    }
)


def can_scan_transition(source: ScanStatus, target: ScanStatus) -> bool:
    return target in SCAN_TRANSITIONS[source]


class SkillStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class FileKind(StrEnum):
    MARKDOWN = "markdown"
    HTML = "html"
    CSS = "css"
    SVG = "svg"
    PNG = "png"
    JPEG = "jpeg"
    WEBP = "webp"
    JSON = "json"
    JAVASCRIPT = "javascript"

    @property
    def is_text(self) -> bool:
        return self in TEXT_KINDS

    @property
    def content_type(self) -> str:
        return CONTENT_TYPES[self]

    @property
    def extension(self) -> str:
        return STORED_EXTENSIONS[self]


TEXT_KINDS: Final = frozenset(
    {FileKind.MARKDOWN, FileKind.HTML, FileKind.CSS, FileKind.SVG, FileKind.JSON, FileKind.JAVASCRIPT}
)
CONTENT_TYPES: Final[Mapping[FileKind, str]] = MappingProxyType(
    {
        FileKind.MARKDOWN: "text/markdown",
        FileKind.HTML: "text/html",
        FileKind.CSS: "text/css",
        FileKind.SVG: "image/svg+xml",
        FileKind.PNG: "image/png",
        FileKind.JPEG: "image/jpeg",
        FileKind.WEBP: "image/webp",
        FileKind.JSON: "application/json",
        FileKind.JAVASCRIPT: "text/javascript",
    }
)
STORED_EXTENSIONS: Final[Mapping[FileKind, str]] = MappingProxyType(
    {
        FileKind.MARKDOWN: "md",
        FileKind.HTML: "html",
        FileKind.CSS: "css",
        FileKind.SVG: "svg",
        FileKind.PNG: "png",
        FileKind.JPEG: "jpg",
        FileKind.WEBP: "webp",
        FileKind.JSON: "json",
        FileKind.JAVASCRIPT: "js",
    }
)
EXTENSION_KINDS: Final[Mapping[str, FileKind]] = MappingProxyType(
    {
        "md": FileKind.MARKDOWN,
        "markdown": FileKind.MARKDOWN,
        "html": FileKind.HTML,
        "htm": FileKind.HTML,
        "css": FileKind.CSS,
        "svg": FileKind.SVG,
        "png": FileKind.PNG,
        "jpg": FileKind.JPEG,
        "jpeg": FileKind.JPEG,
        "webp": FileKind.WEBP,
        "json": FileKind.JSON,
        "js": FileKind.JAVASCRIPT,
        "mjs": FileKind.JAVASCRIPT,
    }
)
PROMPT_KINDS: Final = frozenset({FileKind.MARKDOWN, FileKind.JSON, FileKind.CSS, FileKind.JAVASCRIPT})
PROMPT_CONTENT_TYPES: Final = tuple(CONTENT_TYPES[kind] for kind in PROMPT_KINDS)
KIND_BY_CONTENT_TYPE: Final[Mapping[str, FileKind]] = MappingProxyType(
    {content_type: kind for kind, content_type in CONTENT_TYPES.items()}
)
