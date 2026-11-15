import base64
import hashlib
import hmac
import secrets
import struct
from datetime import datetime
from typing import Final
from urllib.parse import quote, urlencode

SECRET_BYTES: Final = 20
DIGITS: Final = 6
PERIOD_SECONDS: Final = 30
WINDOW_STEPS: Final = 1
ISSUER: Final = "Motionile"
DYNAMIC_TRUNCATION_MASK: Final = 0x0F
THIRTY_ONE_BIT_MASK: Final = 0x7FFFFFFF


def new_secret() -> bytes:
    return secrets.token_bytes(SECRET_BYTES)


def encode_secret(secret: bytes) -> str:
    return base64.b32encode(secret).decode().rstrip("=")


def time_step(moment: datetime) -> int:
    return int(moment.timestamp()) // PERIOD_SECONDS


def code_at(secret: bytes, step: int, *, digits: int = DIGITS) -> str:
    digest = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & DYNAMIC_TRUNCATION_MASK
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & THIRTY_ONE_BIT_MASK
    return str(value % 10**digits).zfill(digits)


def matching_step(secret: bytes, code: str, moment: datetime, *, last_used_step: int | None) -> int | None:
    current = time_step(moment)
    matched: int | None = None
    for step in range(current - WINDOW_STEPS, current + WINDOW_STEPS + 1):
        equal = hmac.compare_digest(code_at(secret, step).encode(), code.encode())
        fresh = last_used_step is None or step > last_used_step
        if equal and fresh:
            matched = step
    return matched


def provisioning_uri(secret: bytes, account_label: str) -> str:
    label = quote(f"{ISSUER}:{account_label}", safe=":@")
    query = urlencode(
        {
            "secret": encode_secret(secret),
            "issuer": ISSUER,
            "algorithm": "SHA1",
            "digits": DIGITS,
            "period": PERIOD_SECONDS,
        }
    )
    return f"otpauth://totp/{label}?{query}"
