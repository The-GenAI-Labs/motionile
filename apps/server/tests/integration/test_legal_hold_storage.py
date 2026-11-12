import hashlib
from uuid import UUID

import pytest
from botocore.exceptions import ClientError

from motionile.core.config import Settings
from motionile.core.storage.s3 import S3Storage
from motionile.modules.media.keys import legal_hold_key
from motionile.modules.safety.quarantine import EVIDENCE_CONTENT_TYPE, LegalHoldVault, evidence_writer_for

REVIEW_ID = UUID("0199eb00-0000-7000-8000-0000000f0001")


@pytest.fixture
async def storage(settings: Settings) -> S3Storage:
    s3 = S3Storage.from_settings(settings.storage)
    await s3.ensure_bucket()
    return s3


async def test_evidence_is_written_with_a_verified_checksum(storage: S3Storage) -> None:
    evidence = b"\xff\xd8\xff\xe0" + bytes(range(256)) * 64
    vault = LegalHoldVault(evidence_writer_for(storage), legal_hold_key)

    preserved = await vault.preserve(REVIEW_ID, evidence, media_type="image/jpeg")

    assert preserved is not None
    info = await storage.head(preserved.key)
    assert info is not None
    assert info.size_bytes == len(evidence)
    assert info.content_type == EVIDENCE_CONTENT_TYPE
    assert info.metadata == {
        "review-id": str(REVIEW_ID),
        "sha256": hashlib.sha256(evidence).hexdigest(),
        "media-type": "image/jpeg",
    }
    stored = b"".join([chunk async for chunk in storage.get(preserved.key)])
    assert stored == evidence


async def test_a_wrong_checksum_is_rejected_by_the_object_store(storage: S3Storage) -> None:
    writer = evidence_writer_for(storage)
    key = legal_hold_key(REVIEW_ID, "0" * 64)

    with pytest.raises(ClientError):
        await writer.write(key, b"evidence", sha256=hashlib.sha256(b"other").digest(), metadata={})

    assert await storage.head(key) is None
