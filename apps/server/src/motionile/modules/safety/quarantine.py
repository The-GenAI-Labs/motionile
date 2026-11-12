import asyncio
import base64
import hashlib
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from http import HTTPStatus
from typing import Final, Protocol
from uuid import UUID

import structlog
from botocore.exceptions import ClientError

from motionile.core.storage.base import Storage
from motionile.core.storage.s3 import S3Storage

logger = structlog.get_logger(__name__)

EVIDENCE_CONTENT_TYPE: Final = "application/octet-stream"
MEDIA_TYPE_PATTERN: Final = re.compile(r"^[a-z]+/[a-z0-9.+-]{1,80}$")
UNKNOWN_MEDIA_TYPE: Final = "application/octet-stream"
DEFAULT_ATTEMPTS: Final = 3
RETRY_PAUSE_SECONDS: Final = 0.5
PRECONDITION_FAILED: Final = "PreconditionFailed"

type LegalHoldKeyBuilder = Callable[[UUID, str], str]
type Pause = Callable[[float], Awaitable[None]]


class EvidenceWriter(Protocol):
    async def write(self, key: str, data: bytes, *, sha256: bytes, metadata: Mapping[str, str]) -> None: ...


async def single_chunk(data: bytes) -> AsyncIterator[bytes]:
    yield data


class S3EvidenceWriter:
    def __init__(self, storage: S3Storage) -> None:
        self._storage = storage

    async def write(self, key: str, data: bytes, *, sha256: bytes, metadata: Mapping[str, str]) -> None:
        try:
            await asyncio.to_thread(
                self._storage.client.put_object,
                Bucket=self._storage.bucket,
                Key=key,
                Body=data,
                ContentType=EVIDENCE_CONTENT_TYPE,
                Metadata=dict(metadata),
                ChecksumSHA256=base64.b64encode(sha256).decode("ascii"),
                IfNoneMatch="*",
            )
        except ClientError as error:
            if not already_written(error):
                raise
            logger.info("safety.legal_hold_already_present")


def already_written(error: ClientError) -> bool:
    details = error.response.get("Error", {})
    status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return details.get("Code") == PRECONDITION_FAILED or status == HTTPStatus.PRECONDITION_FAILED


class StorageEvidenceWriter:
    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    async def write(self, key: str, data: bytes, *, sha256: bytes, metadata: Mapping[str, str]) -> None:  # noqa: ARG002
        await self._storage.put(key, single_chunk(data), content_type=EVIDENCE_CONTENT_TYPE, metadata=metadata)


def evidence_writer_for(storage: Storage) -> EvidenceWriter:
    if isinstance(storage, S3Storage):
        return S3EvidenceWriter(storage)
    return StorageEvidenceWriter(storage)


@dataclass(frozen=True, slots=True)
class PreservedEvidence:
    key: str
    sha256_hex: str
    size_bytes: int


def safe_media_type(media_type: str) -> str:
    normalized = media_type.strip().lower()
    return normalized if MEDIA_TYPE_PATTERN.fullmatch(normalized) else UNKNOWN_MEDIA_TYPE


class LegalHoldVault:
    def __init__(
        self,
        writer: EvidenceWriter,
        key_for: LegalHoldKeyBuilder,
        *,
        attempts: int = DEFAULT_ATTEMPTS,
        pause: Pause = asyncio.sleep,
    ) -> None:
        if attempts < 1:
            raise ValueError("the legal-hold vault needs at least one attempt")
        self._writer = writer
        self._key_for = key_for
        self._attempts = attempts
        self._pause = pause

    async def preserve(self, review_id: UUID, data: bytes, *, media_type: str) -> PreservedEvidence | None:
        digest = hashlib.sha256(data).digest()
        key = self._key_for(review_id, digest.hex())
        metadata = {"review-id": str(review_id), "sha256": digest.hex(), "media-type": safe_media_type(media_type)}
        for attempt in range(1, self._attempts + 1):
            try:
                await self._writer.write(key, data, sha256=digest, metadata=metadata)
            except Exception as error:
                logger.error(
                    "safety.legal_hold_write_failed",
                    review_id=str(review_id),
                    attempt=attempt,
                    error=type(error).__name__,
                )
                if attempt < self._attempts:
                    await self._pause(RETRY_PAUSE_SECONDS * attempt)
                continue
            logger.info("safety.legal_hold_preserved", review_id=str(review_id), size=len(data))
            return PreservedEvidence(key=key, sha256_hex=digest.hex(), size_bytes=len(data))
        return None
