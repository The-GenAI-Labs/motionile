import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Final, Protocol, cast

import boto3
import structlog
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID, ObjectIdentifier

from motionile.core.config import AppEnv, Settings
from motionile.core.metrics import emit_signing_certificate_days_left
from motionile.engine.provenance.c2pa_sign import IngredientFile, SignedAsset, SigningKey, sign_file
from motionile.engine.provenance.manifest import DigitalSourceType, Ingredient, ManifestFacts, build_manifest
from motionile.engine.provenance.trust import DEFAULT_MEMORY_THRESHOLD_MB, TrustPolicy, days_until_expiry
from motionile.engine.provenance.types import AiDisclosure
from motionile.engine.provenance.verify import Expectation, TrustLevel, VerificationResult, verify_file

KMS_MESSAGE_TYPE: Final = "DIGEST"
KMS_SIGNING_ALGORITHM: Final = "ECDSA_SHA_256"
KMS_ARN_REGION_FIELD: Final = 3
C2PA_CLAIM_SIGNING: Final = ObjectIdentifier("1.3.6.1.4.1.62558.2.1")
DOCUMENT_SIGNING: Final = ObjectIdentifier("1.3.6.1.5.5.7.3.36")
DEVELOPMENT_ORGANIZATION: Final = "Motionile Development"
DEVELOPMENT_VALIDITY: Final = timedelta(days=30)
CLOCK_SKEW: Final = timedelta(minutes=5)
EPHEMERAL_ENVIRONMENTS: Final = frozenset({AppEnv.LOCAL, AppEnv.CI})

logger = structlog.get_logger(__name__)


class KmsSignClient(Protocol):
    def sign(self, **request: object) -> Mapping[str, object]: ...


class ProvenanceConfigurationError(Exception):
    pass


class ProvenanceFailedError(Exception):
    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("The signed output failed its round-trip verification.")
        self.problems = tuple(problems)


@dataclass(frozen=True, slots=True)
class LocalSigningKey:
    private_key: ec.EllipticCurvePrivateKey
    certificate_chain: bytes
    tsa_url: str | None = None

    def sign(self, data: bytes) -> bytes:
        return self.private_key.sign(data, ec.ECDSA(hashes.SHA256()))


@dataclass(frozen=True, slots=True)
class KmsSigningKey:
    client: KmsSignClient
    key_arn: str
    certificate_chain: bytes
    tsa_url: str | None = None

    def sign(self, data: bytes) -> bytes:
        response = self.client.sign(
            KeyId=self.key_arn,
            Message=hashlib.sha256(data).digest(),
            MessageType=KMS_MESSAGE_TYPE,
            SigningAlgorithm=KMS_SIGNING_ALGORITHM,
        )
        signature = response.get("Signature")
        if not isinstance(signature, bytes) or not signature:
            raise ProvenanceConfigurationError("KMS returned no signature")
        return signature


@dataclass(frozen=True, slots=True)
class DevelopmentChain:
    private_key: ec.EllipticCurvePrivateKey
    chain_pem: bytes
    root_pem: bytes


def subject(common_name: str) -> x509.Name:
    return x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, DEVELOPMENT_ORGANIZATION),
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "FOR TESTING ONLY"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )


def key_usage(*, signer: bool) -> x509.KeyUsage:
    return x509.KeyUsage(
        digital_signature=signer,
        content_commitment=signer,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=False,
        key_cert_sign=not signer,
        crl_sign=not signer,
        encipher_only=False,
        decipher_only=False,
    )


def issue_certificate(  # noqa: PLR0913
    name: str,
    public_key: ec.EllipticCurvePublicKey,
    issuer: x509.Name,
    issuer_key: ec.EllipticCurvePrivateKey,
    now: datetime,
    *,
    ca: bool,
) -> x509.Certificate:
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject(name))
        .issuer_name(issuer)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - CLOCK_SKEW)
        .not_valid_after(now + DEVELOPMENT_VALIDITY)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()), critical=False)
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .add_extension(key_usage(signer=not ca), critical=True)
    )
    if not ca:
        builder = builder.add_extension(
            x509.ExtendedKeyUsage([C2PA_CLAIM_SIGNING, ExtendedKeyUsageOID.EMAIL_PROTECTION, DOCUMENT_SIGNING]),
            critical=True,
        )
    return builder.sign(issuer_key, hashes.SHA256())


def pem_of(*certificates: x509.Certificate) -> bytes:
    return b"".join(certificate.public_bytes(serialization.Encoding.PEM) for certificate in certificates)


def development_chain(now: datetime | None = None) -> DevelopmentChain:
    moment = now or datetime.now(UTC)
    root_key = ec.generate_private_key(ec.SECP256R1())
    root_name = subject("Motionile Development Root CA")
    root = issue_certificate(
        "Motionile Development Root CA", root_key.public_key(), root_name, root_key, moment, ca=True
    )
    intermediate_key = ec.generate_private_key(ec.SECP256R1())
    intermediate = issue_certificate(
        "Motionile Development Intermediate CA", intermediate_key.public_key(), root.subject, root_key, moment, ca=True
    )
    signer_key = ec.generate_private_key(ec.SECP256R1())
    signer = issue_certificate(
        "Motionile Development Claim Signer",
        signer_key.public_key(),
        intermediate.subject,
        intermediate_key,
        moment,
        ca=False,
    )
    return DevelopmentChain(signer_key, pem_of(signer, intermediate), pem_of(root))


@cache
def process_development_chain() -> DevelopmentChain:
    return development_chain()


@dataclass(frozen=True, slots=True)
class SignedOutput:
    path: Path
    manifest_sha256: bytes
    certificate_serial: str
    trust: TrustLevel


@dataclass(frozen=True, slots=True)
class ContentSigner:
    key: SigningKey
    trust: TrustPolicy
    release_version: str
    memory_threshold_mb: int = DEFAULT_MEMORY_THRESHOLD_MB

    async def sign_video(
        self,
        src: Path,
        dst: Path,
        *,
        title: str,
        ingredients: Sequence[IngredientFile],
        disclosure: AiDisclosure,
    ) -> SignedOutput:
        facts = ManifestFacts(title, "video/mp4")
        listed: list[Ingredient] = [item.ingredient for item in ingredients]
        manifest = build_manifest(facts, listed, disclosure, self.release_version)
        signed = await sign_file(
            src,
            dst,
            facts.media_type,
            manifest,
            self.key,
            ingredients=ingredients,
            memory_threshold_mb=self.memory_threshold_mb,
        )
        return await self.verified(signed, facts.media_type, Expectation(facts.source_type, len(listed), disclosure))

    async def sign_image(
        self, src: Path, dst: Path, media_type: str, *, title: str, disclosure: AiDisclosure
    ) -> SignedOutput:
        facts = ManifestFacts(title, media_type)
        manifest = build_manifest(facts, (), disclosure, self.release_version)
        signed = await sign_file(src, dst, media_type, manifest, self.key, memory_threshold_mb=self.memory_threshold_mb)
        return await self.verified(signed, media_type, Expectation(facts.source_type, 0, disclosure))

    async def verify(
        self, path: Path, media_type: str, expected: Expectation, *, manifest_sha256: bytes
    ) -> SignedOutput:
        result = await verify_file(path, media_type, self.trust, expected)
        return self.accepted(path, result, manifest_sha256)

    async def verified(self, signed: SignedAsset, media_type: str, expected: Expectation) -> SignedOutput:
        result = await verify_file(signed.path, media_type, self.trust, expected)
        return self.accepted(signed.path, result, signed.manifest_sha256)

    @staticmethod
    def accepted(path: Path, result: VerificationResult, manifest_sha256: bytes) -> SignedOutput:
        if not result.ok or result.trust is None or result.certificate_serial is None:
            logger.warning("media.provenance_verification_failed", problems=list(result.problems))
            raise ProvenanceFailedError(result.problems or ("certificate_serial_missing",))
        return SignedOutput(path, manifest_sha256, result.certificate_serial, result.trust)

    def report_certificate_expiry(self, now: datetime) -> None:
        emit_signing_certificate_days_left(days_until_expiry(self.key.certificate_chain, now))


def expected_video(ingredient_count: int, disclosure: AiDisclosure) -> Expectation:
    return Expectation(DigitalSourceType.COMPOSITE_SYNTHETIC, ingredient_count, disclosure)


def expected_image(disclosure: AiDisclosure) -> Expectation:
    return Expectation(DigitalSourceType.COMPOSITE_SYNTHETIC, 0, disclosure)


@dataclass(frozen=True, slots=True)
class SignerConfig:
    env: AppEnv
    signer: str
    kms_key_arn: str | None
    chain_pem: bytes | None
    private_key_pem: str | None
    tsa_url: str | None
    anchors_pem: bytes | None
    release_version: str


def signer_config(settings: Settings) -> SignerConfig:
    provenance = settings.provenance
    private_key = provenance.local_private_key_pem
    return SignerConfig(
        env=settings.app.env,
        signer=provenance.signer,
        kms_key_arn=provenance.kms_key_arn,
        chain_pem=provenance.certificate_chain,
        private_key_pem=private_key.get_secret_value() if private_key is not None else None,
        tsa_url=provenance.tsa_url,
        anchors_pem=provenance.trust_anchors,
        release_version=settings.observability.release_version,
    )


def kms_region(key_arn: str) -> str:
    return key_arn.split(":")[KMS_ARN_REGION_FIELD]


def kms_key(config: SignerConfig) -> SigningKey:
    if config.kms_key_arn is None or config.chain_pem is None:
        raise ProvenanceConfigurationError("the KMS signer needs PROVENANCE_KMS_KEY_ARN and PROVENANCE_CERT_CHAIN_PEM")
    client = cast(KmsSignClient, boto3.client("kms", region_name=kms_region(config.kms_key_arn)))
    return KmsSigningKey(client, config.kms_key_arn, config.chain_pem, config.tsa_url)


def configured_local_key(config: SignerConfig) -> SigningKey | None:
    if config.private_key_pem is None or config.chain_pem is None:
        return None
    loaded = serialization.load_pem_private_key(config.private_key_pem.replace("\\n", "\n").encode(), password=None)
    if not isinstance(loaded, ec.EllipticCurvePrivateKey):
        raise ProvenanceConfigurationError("PROVENANCE_LOCAL_PRIVATE_KEY_PEM must be an EC P-256 key")
    return LocalSigningKey(loaded, config.chain_pem, config.tsa_url)


@cache
def cached_signer(config: SignerConfig) -> ContentSigner:
    anchors = config.anchors_pem
    key: SigningKey | None = kms_key(config) if config.signer == "kms" else configured_local_key(config)
    if key is None:
        if config.env not in EPHEMERAL_ENVIRONMENTS:
            raise ProvenanceConfigurationError("a deployed render worker needs a configured signing key")
        chain = process_development_chain()
        key = LocalSigningKey(chain.private_key, chain.chain_pem)
        anchors = chain.root_pem if anchors is None else anchors + chain.root_pem
    trust = TrustPolicy(anchors, require_trusted=anchors is not None, require_timestamp=config.tsa_url is not None)
    return ContentSigner(key, trust, config.release_version)


def content_signer_for(settings: Settings) -> ContentSigner | None:
    if not settings.provenance.enabled:
        return None
    return cached_signer(signer_config(settings))
