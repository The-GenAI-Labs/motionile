import base64
import binascii
import hashlib
import hmac
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

MAX_SIGNED_REQUEST_CHARS: Final = 8192
ALGORITHM: Final = "HMAC-SHA256"
CLOCK_SKEW: Final = timedelta(minutes=5)
DEFAULT_MAX_AGE: Final = timedelta(minutes=15)
USER_ID_CHARS: Final = frozenset("0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_-")
MAX_USER_ID_CHARS: Final = 64
URL_SAFE_TO_STANDARD: Final = str.maketrans("-_", "+/")


class SignedRequestError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SignedPayload(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, coerce_numbers_to_str=True)

    algorithm: str
    user_id: str
    issued_at: int | None = None
    expires: int | None = None


@dataclass(frozen=True, slots=True)
class VerifiedRequest:
    user_id: str
    issued_at: datetime
    secret_index: int


def decode_segment(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    try:
        return base64.b64decode(segment.translate(URL_SAFE_TO_STANDARD) + padding, validate=True)
    except (binascii.Error, ValueError):
        raise SignedRequestError("malformed_segment") from None


def parse_payload(raw: bytes) -> SignedPayload:
    try:
        return SignedPayload.model_validate_json(raw)
    except ValidationError:
        raise SignedRequestError("malformed_payload") from None


def signature_matches(signature: bytes, encoded_payload: str, secrets: Sequence[SecretStr]) -> int | None:
    matched: int | None = None
    for index, secret in enumerate(secrets):
        expected = hmac.new(
            secret.get_secret_value().encode(), encoded_payload.encode("ascii"), hashlib.sha256
        ).digest()
        if hmac.compare_digest(expected, signature) and matched is None:
            matched = index
    return matched


def check_user_id(user_id: str) -> None:
    if not user_id or len(user_id) > MAX_USER_ID_CHARS or not set(user_id) <= USER_ID_CHARS:
        raise SignedRequestError("invalid_user_id")


def instant_of(timestamp: int) -> datetime:
    try:
        return datetime.fromtimestamp(timestamp, UTC)
    except (OverflowError, OSError, ValueError):
        raise SignedRequestError("timestamp_out_of_range") from None


def check_times(payload: SignedPayload, now: datetime, max_age: timedelta) -> datetime:
    if payload.issued_at is None:
        raise SignedRequestError("missing_issued_at")
    issued_at = instant_of(payload.issued_at)
    if issued_at > now + CLOCK_SKEW:
        raise SignedRequestError("issued_in_the_future")
    if now - issued_at > max_age:
        raise SignedRequestError("replay_window_exceeded")
    if payload.expires and instant_of(payload.expires) + CLOCK_SKEW < now:
        raise SignedRequestError("expired")
    return issued_at


def verify_signed_request(
    value: str, secrets: Sequence[SecretStr], *, now: datetime, max_age: timedelta = DEFAULT_MAX_AGE
) -> VerifiedRequest:
    if not value or len(value) > MAX_SIGNED_REQUEST_CHARS or not value.isascii() or value.count(".") != 1:
        raise SignedRequestError("malformed")
    encoded_signature, encoded_payload = value.split(".", 1)
    signature = decode_segment(encoded_signature)
    payload_bytes = decode_segment(encoded_payload)
    payload = parse_payload(payload_bytes)
    if payload.algorithm.upper() != ALGORITHM:
        raise SignedRequestError("unsupported_algorithm")
    matched = signature_matches(signature, encoded_payload, secrets)
    if matched is None:
        raise SignedRequestError("signature_mismatch")
    check_user_id(payload.user_id)
    return VerifiedRequest(payload.user_id, check_times(payload, now, max_age), matched)
