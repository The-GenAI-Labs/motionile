from datetime import UTC, datetime, timedelta
from functools import lru_cache

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

VALIDITY = timedelta(days=7)
CLOCK_SKEW = timedelta(minutes=5)


def certificate_name(common_name: str) -> x509.Name:
    return x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Motionile Tests"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )


def certificate(
    subject: str, issuer: str, public_key: ec.EllipticCurvePublicKey, signer: ec.EllipticCurvePrivateKey, *, ca: bool
) -> x509.Certificate:
    now = datetime.now(UTC)
    return (
        x509.CertificateBuilder()
        .subject_name(certificate_name(subject))
        .issuer_name(certificate_name(issuer))
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - CLOCK_SKEW)
        .not_valid_after(now + VALIDITY)
        .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True)
        .sign(signer, hashes.SHA256())
    )


def pem(*certificates: x509.Certificate) -> str:
    return b"".join(item.public_bytes(serialization.Encoding.PEM) for item in certificates).decode()


@lru_cache(maxsize=1)
def signing_chain_pem() -> str:
    root_key = ec.generate_private_key(ec.SECP256R1())
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    root = certificate("Motionile Test Root", "Motionile Test Root", root_key.public_key(), root_key, ca=True)
    leaf = certificate("Motionile Test Signer", "Motionile Test Root", leaf_key.public_key(), root_key, ca=False)
    return pem(leaf, root)


@lru_cache(maxsize=1)
def root_certificate_pem() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    return pem(certificate("Motionile Test Anchor", "Motionile Test Anchor", key.public_key(), key, ca=True))


@lru_cache(maxsize=1)
def self_signed_pair_pem() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    other = ec.generate_private_key(ec.SECP256R1())
    leaf = certificate("Motionile Self Signed", "Motionile Self Signed", key.public_key(), key, ca=False)
    issuer = certificate("Motionile Other Root", "Motionile Other Root", other.public_key(), other, ca=True)
    return pem(leaf, issuer)


def private_key_pem(curve: ec.EllipticCurve) -> str:
    key = ec.generate_private_key(curve)
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
