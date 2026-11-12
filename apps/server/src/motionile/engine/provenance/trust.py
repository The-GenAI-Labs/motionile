from dataclasses import dataclass
from datetime import datetime
from typing import Final

from cryptography import x509
from pydantic import JsonValue

DEFAULT_MEMORY_THRESHOLD_MB: Final = 64
SECONDS_PER_DAY: Final = 86_400


@dataclass(frozen=True, slots=True)
class TrustPolicy:
    anchors_pem: bytes | None = None
    require_trusted: bool = False
    require_timestamp: bool = False

    def __post_init__(self) -> None:
        if self.require_trusted and self.anchors_pem is None:
            raise ValueError("trusted verification needs trust anchors")
        if self.anchors_pem is not None:
            x509.load_pem_x509_certificates(self.anchors_pem)


def c2pa_settings(
    trust: TrustPolicy | None = None, *, memory_threshold_mb: int = DEFAULT_MEMORY_THRESHOLD_MB
) -> dict[str, JsonValue]:
    if memory_threshold_mb < 1:
        raise ValueError("the memory threshold is at least one megabyte")
    settings: dict[str, JsonValue] = {
        "verify": {"remote_manifest_fetch": False, "ocsp_fetch": False},
        "builder": {"thumbnail": {"enabled": False}},
        "core": {"backing_store_memory_threshold_in_mb": memory_threshold_mb},
    }
    if trust is not None and trust.anchors_pem is not None:
        settings["trust"] = {"user_anchors": trust.anchors_pem.decode("ascii")}
    return settings


def chain_certificates(chain_pem: bytes) -> list[x509.Certificate]:
    certificates = x509.load_pem_x509_certificates(chain_pem)
    if not certificates:
        raise ValueError("the certificate chain is empty")
    return certificates


def signing_certificate(chain_pem: bytes) -> x509.Certificate:
    return chain_certificates(chain_pem)[0]


def certificate_serial(chain_pem: bytes) -> str:
    return str(signing_certificate(chain_pem).serial_number)


def days_until_expiry(chain_pem: bytes, now: datetime) -> int:
    remaining = signing_certificate(chain_pem).not_valid_after_utc - now
    return int(remaining.total_seconds() // SECONDS_PER_DAY)
