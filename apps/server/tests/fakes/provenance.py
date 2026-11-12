import io
import struct
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed
from cryptography.x509.oid import NameOID
from PIL import Image

from motionile.modules.media.provenance_signing import DevelopmentChain, LocalSigningKey, development_chain

MOVIE_TIMESCALE = 1000
IDENTITY_MATRIX = (0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000)


def box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def movie_header(duration_ms: int) -> bytes:
    payload = (
        b"\x00\x00\x00\x00"
        + struct.pack(">IIII", 0, 0, MOVIE_TIMESCALE, duration_ms)
        + struct.pack(">IH", 0x00010000, 0x0100)
        + b"\x00" * 10
        + struct.pack(">9I", *IDENTITY_MATRIX)
        + b"\x00" * 24
        + struct.pack(">I", 2)
    )
    return box(b"mvhd", payload)


def tiny_mp4(*, duration_ms: int = 1000, moov_first: bool = True, payload: bytes = b"\x00" * 64) -> bytes:
    file_type = box(b"ftyp", b"isom" + struct.pack(">I", 512) + b"isomiso2mp41")
    movie = box(b"moov", movie_header(duration_ms))
    data = box(b"mdat", payload)
    return file_type + (movie + data if moov_first else data + movie)


def tiny_image(
    image_format: str,
    *,
    mode: str = "RGB",
    size: tuple[int, int] = (32, 18),
    options: Mapping[str, object] | None = None,
) -> bytes:
    color: tuple[int, ...] = (40, 120, 200, 128) if mode == "RGBA" else (40, 120, 200)
    buffer = io.BytesIO()
    Image.new(mode, size, color).save(buffer, format=image_format, **dict(options or {}))
    return buffer.getvalue()


@cache
def shared_chain() -> DevelopmentChain:
    return development_chain()


def chain_key(chain: DevelopmentChain | None = None) -> LocalSigningKey:
    used = chain or shared_chain()
    return LocalSigningKey(used.private_key, used.chain_pem)


def self_signed_key() -> LocalSigningKey:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Motionile Self Signed")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return LocalSigningKey(key, certificate.public_bytes(serialization.Encoding.PEM))


@dataclass
class FailingKey:
    certificate_chain: bytes
    error: Exception
    tsa_url: str | None = None

    def sign(self, data: bytes) -> bytes:
        del data
        raise self.error


@dataclass
class RecordingKmsClient:
    private_key: ec.EllipticCurvePrivateKey
    requests: list[dict[str, object]]

    def sign(self, **request: object) -> dict[str, object]:
        self.requests.append(dict(request))
        message = request["Message"]
        assert isinstance(message, bytes)
        return {"Signature": self.private_key.sign(message, ec.ECDSA(Prehashed(hashes.SHA256())))}
