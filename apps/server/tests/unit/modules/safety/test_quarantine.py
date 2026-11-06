import base64
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast
from uuid import UUID

import pytest
from botocore.exceptions import ClientError
from tests.fakes.storage import InMemoryStorage

from motionile.core.storage.s3 import S3Storage
from motionile.modules.media.keys import legal_hold_key
from motionile.modules.safety.quarantine import (
    EVIDENCE_CONTENT_TYPE,
    LegalHoldVault,
    S3EvidenceWriter,
    StorageEvidenceWriter,
    evidence_writer_for,
)

if TYPE_CHECKING:
    from types_boto3_s3.client import S3Client

REVIEW_ID = UUID("0199eb00-0000-7000-8000-00000000a001")
EVIDENCE = b"\xff\xd8\xff\xe0quarantined bytes"
EVIDENCE_SHA256 = hashlib.sha256(EVIDENCE).hexdigest()


@dataclass
class FlakyWriter:
    failures: int
    writes: list[tuple[str, bytes, bytes, dict[str, str]]] = field(
        default_factory=list[tuple[str, bytes, bytes, dict[str, str]]]
    )
    attempts: int = 0

    async def write(self, key: str, data: bytes, *, sha256: bytes, metadata: Mapping[str, str]) -> None:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise ConnectionError("storage unreachable")
        self.writes.append((key, data, sha256, dict(metadata)))


@dataclass
class Pauses:
    seconds: list[float] = field(default_factory=list[float])

    async def __call__(self, delay: float) -> None:
        self.seconds.append(delay)


async def test_evidence_is_written_once_under_the_legal_hold_key() -> None:
    storage = InMemoryStorage()
    vault = LegalHoldVault(StorageEvidenceWriter(storage), legal_hold_key)

    preserved = await vault.preserve(REVIEW_ID, EVIDENCE, media_type="image/jpeg")

    expected_key = f"legal-hold/{REVIEW_ID}/{EVIDENCE_SHA256}"
    assert preserved is not None
    assert (preserved.key, preserved.sha256_hex, preserved.size_bytes) == (expected_key, EVIDENCE_SHA256, len(EVIDENCE))
    assert list(storage.objects) == [expected_key]
    stored = storage.objects[expected_key]
    assert stored.data == EVIDENCE
    assert stored.content_type == EVIDENCE_CONTENT_TYPE
    assert stored.metadata == {"review-id": str(REVIEW_ID), "sha256": EVIDENCE_SHA256, "media-type": "image/jpeg"}


async def test_the_vault_offers_no_way_to_read_evidence_back() -> None:
    vault = LegalHoldVault(StorageEvidenceWriter(InMemoryStorage()), legal_hold_key)

    public = {name for name in dir(vault) if not name.startswith("_")}

    assert public == {"preserve"}


async def test_unexpected_media_types_are_not_written_into_metadata() -> None:
    writer = FlakyWriter(failures=0)
    vault = LegalHoldVault(writer, legal_hold_key)

    await vault.preserve(REVIEW_ID, EVIDENCE, media_type="text/html; charset=<script>")

    assert writer.writes[0][3]["media-type"] == "application/octet-stream"


async def test_transient_write_failures_are_retried_with_a_pause() -> None:
    writer = FlakyWriter(failures=2)
    pauses = Pauses()
    vault = LegalHoldVault(writer, legal_hold_key, pause=pauses)

    preserved = await vault.preserve(REVIEW_ID, EVIDENCE, media_type="image/png")

    assert preserved is not None
    assert writer.attempts == 3
    assert pauses.seconds == [0.5, 1.0]
    assert writer.writes[0][2] == hashlib.sha256(EVIDENCE).digest()


async def test_persistent_failures_return_none_instead_of_raising() -> None:
    writer = FlakyWriter(failures=10)
    pauses = Pauses()
    vault = LegalHoldVault(writer, legal_hold_key, attempts=3, pause=pauses)

    assert await vault.preserve(REVIEW_ID, EVIDENCE, media_type="image/png") is None
    assert writer.attempts == 3
    assert pauses.seconds == [0.5, 1.0]


def test_the_vault_needs_at_least_one_attempt() -> None:
    with pytest.raises(ValueError, match="at least one attempt"):
        LegalHoldVault(FlakyWriter(failures=0), legal_hold_key, attempts=0)


@dataclass
class RecordingS3Client:
    calls: list[tuple[str, dict[str, object]]] = field(default_factory=list[tuple[str, dict[str, object]]])
    failure: ClientError | None = None

    def put_object(self, **arguments: object) -> dict[str, object]:
        self.calls.append(("put_object", arguments))
        if self.failure is not None:
            raise self.failure
        return {}

    def head_object(self, **arguments: object) -> dict[str, object]:
        self.calls.append(("head_object", arguments))
        raise PermissionError("the application role cannot read legal-hold objects")


async def test_s3_evidence_is_put_with_a_checksum_and_never_read_back() -> None:
    client = RecordingS3Client()
    storage = S3Storage(cast("S3Client", client), "motionile-media")
    vault = LegalHoldVault(evidence_writer_for(storage), legal_hold_key)

    preserved = await vault.preserve(REVIEW_ID, EVIDENCE, media_type="image/png")

    assert preserved is not None
    assert [name for name, _ in client.calls] == ["put_object"]
    arguments = client.calls[0][1]
    assert arguments["Bucket"] == "motionile-media"
    assert arguments["Key"] == f"legal-hold/{REVIEW_ID}/{EVIDENCE_SHA256}"
    assert arguments["Body"] == EVIDENCE
    assert arguments["ContentType"] == EVIDENCE_CONTENT_TYPE
    assert arguments["ChecksumSHA256"] == base64.b64encode(hashlib.sha256(EVIDENCE).digest()).decode()
    assert arguments["IfNoneMatch"] == "*"
    assert arguments["Metadata"] == {"review-id": str(REVIEW_ID), "sha256": EVIDENCE_SHA256, "media-type": "image/png"}


def s3_error(code: str, status: int) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": code},
            "ResponseMetadata": {
                "RequestId": "request",
                "HostId": "host",
                "HTTPStatusCode": status,
                "HTTPHeaders": {},
                "RetryAttempts": 0,
            },
        },
        "PutObject",
    )


async def test_an_existing_object_counts_as_preserved_because_overwrites_are_refused() -> None:
    client = RecordingS3Client(failure=s3_error("PreconditionFailed", 412))
    vault = LegalHoldVault(evidence_writer_for(S3Storage(cast("S3Client", client), "motionile-media")), legal_hold_key)

    preserved = await vault.preserve(REVIEW_ID, EVIDENCE, media_type="image/png")

    assert preserved is not None
    assert [name for name, _ in client.calls] == ["put_object"]


async def test_other_storage_errors_are_retried_and_reported() -> None:
    client = RecordingS3Client(failure=s3_error("AccessDenied", 403))
    pauses = Pauses()
    vault = LegalHoldVault(
        evidence_writer_for(S3Storage(cast("S3Client", client), "motionile-media")), legal_hold_key, pause=pauses
    )

    assert await vault.preserve(REVIEW_ID, EVIDENCE, media_type="image/png") is None
    assert len(client.calls) == 3


def test_generic_storage_gets_the_generic_writer() -> None:
    writer = evidence_writer_for(InMemoryStorage())

    assert isinstance(writer, StorageEvidenceWriter)
    assert not isinstance(writer, S3EvidenceWriter)
