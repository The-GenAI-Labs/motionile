import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID
from pydantic import SecretStr
from tests.fakes.provenance import RecordingKmsClient, chain_key, shared_chain, tiny_image, tiny_mp4
from tests.fakes.settings import deployed_settings, make_settings

from motionile.core.config import AppEnv, ProvenanceSettings
from motionile.engine.provenance import AiDisclosure
from motionile.engine.provenance.trust import TrustPolicy
from motionile.engine.provenance.verify import TrustLevel
from motionile.modules.media.provenance_signing import (
    C2PA_CLAIM_SIGNING,
    ContentSigner,
    KmsSigningKey,
    LocalSigningKey,
    ProvenanceConfigurationError,
    ProvenanceFailedError,
    cached_signer,
    content_signer_for,
    development_chain,
    expected_video,
    kms_region,
    signer_config,
)

KMS_ARN = "arn:aws:kms:ap-south-1:123456789012:key/0199eb00-0000-7000-8000-000000000031"


def signer(key: LocalSigningKey | KmsSigningKey | None = None) -> ContentSigner:
    return ContentSigner(key or chain_key(), TrustPolicy(shared_chain().root_pem, require_trusted=True), "1.0.0")


def test_the_development_chain_follows_the_c2pa_certificate_profile() -> None:
    chain = development_chain()

    certificates = x509.load_pem_x509_certificates(chain.chain_pem)
    leaf, intermediate = certificates
    root = x509.load_pem_x509_certificate(chain.root_pem)
    assert leaf.issuer == intermediate.subject
    assert intermediate.issuer == root.subject
    assert leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is False
    usage = leaf.extensions.get_extension_for_class(x509.KeyUsage).value
    assert usage.digital_signature
    assert not usage.key_cert_sign
    purposes = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert C2PA_CLAIM_SIGNING in purposes
    assert ExtendedKeyUsageOID.EMAIL_PROTECTION in purposes


def test_the_kms_key_signs_a_sha256_digest_with_ecdsa() -> None:
    private_key = ec.generate_private_key(ec.SECP256R1())
    client = RecordingKmsClient(private_key, [])
    key = KmsSigningKey(client, KMS_ARN, shared_chain().chain_pem)

    signature = key.sign(b"claim bytes")

    assert client.requests == [
        {
            "KeyId": KMS_ARN,
            "Message": hashlib.sha256(b"claim bytes").digest(),
            "MessageType": "DIGEST",
            "SigningAlgorithm": "ECDSA_SHA_256",
        }
    ]
    private_key.public_key().verify(signature, b"claim bytes", ec.ECDSA(hashes.SHA256()))


def test_an_empty_kms_answer_is_an_error() -> None:
    class EmptyClient:
        def sign(self, **request: object) -> dict[str, object]:
            del request
            return {}

    key = KmsSigningKey(EmptyClient(), KMS_ARN, shared_chain().chain_pem)

    with pytest.raises(ProvenanceConfigurationError):
        key.sign(b"claim")


async def test_a_kms_backed_signer_produces_a_verified_video(tmp_path: Path) -> None:
    chain = shared_chain()
    key = KmsSigningKey(RecordingKmsClient(chain.private_key, []), KMS_ARN, chain.chain_pem)
    source = tmp_path / "video.mp4"
    source.write_bytes(tiny_mp4())

    output = await signer(key).sign_video(
        source,
        tmp_path / "signed.mp4",
        title="Motionile video 16:9",
        ingredients=(),
        disclosure=AiDisclosure.AI_ASSISTED,
    )

    assert output.trust is TrustLevel.TRUSTED
    assert len(output.manifest_sha256) == 32


async def test_a_signed_poster_is_verified(tmp_path: Path) -> None:
    source = tmp_path / "poster.jpg"
    source.write_bytes(tiny_image("JPEG"))

    output = await signer().sign_image(
        source, tmp_path / "signed.jpg", "image/jpeg", title="Motionile poster", disclosure=AiDisclosure.AI_ASSISTED
    )

    assert output.trust is TrustLevel.TRUSTED


async def test_verification_failures_raise_with_their_problems(tmp_path: Path) -> None:
    source = tmp_path / "video.mp4"
    source.write_bytes(tiny_mp4())

    with pytest.raises(ProvenanceFailedError) as raised:
        await signer().verify(
            source, "video/mp4", expected_video(0, AiDisclosure.AI_ASSISTED), manifest_sha256=b"\x00" * 32
        )

    assert raised.value.problems == ("manifest_missing",)


def test_a_disabled_provenance_has_no_signer() -> None:
    settings = make_settings().model_copy(update={"provenance": ProvenanceSettings(enabled=False)})

    assert content_signer_for(settings) is None


def test_ci_without_a_key_signs_with_a_cached_development_chain() -> None:
    first = content_signer_for(make_settings())
    second = content_signer_for(make_settings())

    assert first is not None
    assert first is second
    assert first.trust.require_trusted
    assert not first.trust.require_timestamp
    assert isinstance(first.key, LocalSigningKey)


def test_a_deployed_worker_without_a_key_is_refused() -> None:
    settings = deployed_settings(AppEnv.STAGING)

    with pytest.raises(ProvenanceConfigurationError):
        cached_signer(signer_config(settings))


def test_a_configured_local_key_and_chain_are_used() -> None:
    chain = development_chain()
    private_pem = chain.private_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    provenance = ProvenanceSettings(
        cert_chain_pem=chain.chain_pem.decode(),
        local_private_key_pem=SecretStr(private_pem),
        trust_anchors_pem=chain.root_pem.decode(),
        tsa_url="http://timestamp.example.com",
    )
    settings = deployed_settings(AppEnv.STAGING).model_copy(update={"provenance": provenance})

    configured = content_signer_for(settings)

    assert configured is not None
    assert configured.key.certificate_chain.strip() == chain.chain_pem.strip()
    assert configured.key.tsa_url == "http://timestamp.example.com"
    assert configured.trust.require_trusted
    assert configured.trust.require_timestamp


def test_the_kms_region_comes_from_the_key_arn() -> None:
    assert kms_region(KMS_ARN) == "ap-south-1"


def test_the_kms_signer_needs_its_chain() -> None:
    settings = deployed_settings(AppEnv.STAGING).model_copy(
        update={"provenance": ProvenanceSettings(signer="kms", kms_key_arn=KMS_ARN)}
    )

    with pytest.raises(ProvenanceConfigurationError):
        cached_signer(signer_config(settings))


def test_certificate_expiry_is_reported_in_days(monkeypatch: pytest.MonkeyPatch) -> None:
    reported: list[float] = []
    monkeypatch.setattr(
        "motionile.modules.media.provenance_signing.emit_signing_certificate_days_left", reported.append
    )
    chain = development_chain()
    now = datetime.now(UTC)
    content = ContentSigner(LocalSigningKey(chain.private_key, chain.chain_pem), TrustPolicy(), "1.0.0")

    content.report_certificate_expiry(now + timedelta(days=10))

    assert reported in ([19], [20])
