from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final


class SourceKind(StrEnum):
    URL = "url"
    DOCUMENT = "document"
    WEB = "web"


class SourceStatus(StrEnum):
    PENDING = "pending"
    INGESTING = "ingesting"
    READY = "ready"
    FAILED = "failed"


class FailureCode(StrEnum):
    URL_BLOCKED = "url_blocked"
    ROBOTS_DISALLOWED = "robots_disallowed"
    FETCH_FAILED = "fetch_failed"
    FETCH_TIMEOUT = "fetch_timeout"
    LOGIN_WALL = "login_wall"
    DOMAIN_BUSY = "domain_busy"
    CONTENT_TOO_LARGE = "content_too_large"
    UNSUPPORTED_CONTENT = "unsupported_content"
    NO_EXTRACTABLE_TEXT = "no_extractable_text"
    EXTRACTION_FAILED = "extraction_failed"
    EXTRACTION_TIMEOUT = "extraction_timeout"
    DUPLICATE_CONTENT = "duplicate_content"
    CHUNK_LIMIT = "chunk_limit"
    EMBEDDING_UNAVAILABLE = "embedding_unavailable"
    DOCUMENT_MISSING = "document_missing"
    PROCESSING_STALLED = "processing_stalled"
    SAFETY_UNAVAILABLE = "safety_unavailable"
    CONTENT_REFUSED = "content_refused"


FAILURE_MESSAGES: Final = MappingProxyType(
    {
        FailureCode.URL_BLOCKED: "This address cannot be fetched.",
        FailureCode.ROBOTS_DISALLOWED: "The site does not allow automated access to this page.",
        FailureCode.FETCH_FAILED: "The page could not be fetched. Check the address and try again.",
        FailureCode.FETCH_TIMEOUT: "The page took too long to respond.",
        FailureCode.LOGIN_WALL: "The page requires a login or a subscription, so it cannot be read.",
        FailureCode.DOMAIN_BUSY: "This site was fetched too often just now. Try again in a minute.",
        FailureCode.CONTENT_TOO_LARGE: "The content is larger than the allowed size.",
        FailureCode.UNSUPPORTED_CONTENT: "This kind of content is not supported.",
        FailureCode.NO_EXTRACTABLE_TEXT: "No readable text was found.",
        FailureCode.EXTRACTION_FAILED: "The text could not be extracted.",
        FailureCode.EXTRACTION_TIMEOUT: "Reading the content took too long.",
        FailureCode.DUPLICATE_CONTENT: "This content is already in your library.",
        FailureCode.CHUNK_LIMIT: "Your library has reached its size limit. Delete a source and try again.",
        FailureCode.EMBEDDING_UNAVAILABLE: "The content could not be indexed right now. Try refreshing later.",
        FailureCode.DOCUMENT_MISSING: "The uploaded file is no longer available. Upload it again.",
        FailureCode.PROCESSING_STALLED: "Processing did not finish. Refresh or upload the source again.",
        FailureCode.SAFETY_UNAVAILABLE: "The content could not be checked right now. Try refreshing later.",
        FailureCode.CONTENT_REFUSED: "The content was refused by a safety check.",
    }
)

EXTRACTION_FAILURES: Final = MappingProxyType(
    {
        "extraction_failed": FailureCode.EXTRACTION_FAILED,
        "unsupported_content": FailureCode.UNSUPPORTED_CONTENT,
        "content_too_large": FailureCode.CONTENT_TOO_LARGE,
        "login_wall": FailureCode.LOGIN_WALL,
        "no_extractable_text": FailureCode.NO_EXTRACTABLE_TEXT,
    }
)

UPLOAD_FORMATS: Final = MappingProxyType(
    {
        "pdf": ("pdf", "application/pdf"),
        "docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        "markdown": ("md", "text/markdown"),
        "text": ("txt", "text/plain"),
    }
)

MAX_TITLE_LENGTH: Final = 500
MAX_URI_LENGTH: Final = 2048
EMBED_BATCH_SIZE: Final = 64
STALLED_INGEST_MINUTES: Final = 60


class IngestFailure(Exception):  # noqa: N818
    def __init__(self, code: FailureCode, *, message: str | None = None) -> None:
        super().__init__(code.value)
        self.code = code
        self.message = message or FAILURE_MESSAGES[code]


@dataclass(frozen=True, slots=True)
class KnowledgeLimits:
    max_sources_per_user: int
    max_chunks_per_user: int
    max_upload_bytes: int
    max_pages: int
    max_characters: int
    url_timeout_seconds: int
    url_max_bytes: int
    domain_rate_limit_per_minute: int


@dataclass(frozen=True, slots=True)
class RetrievalLimits:
    token_budget: int
    top_k: int
    rerank_enabled: bool


def fit_title(value: str | None, fallback: str) -> str:
    cleaned = " ".join((value or "").split())[:MAX_TITLE_LENGTH].strip()
    return cleaned or fallback[:MAX_TITLE_LENGTH]
