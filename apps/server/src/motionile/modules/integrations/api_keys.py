import re
import secrets
import string
from dataclasses import dataclass
from typing import Final

from motionile.core.security.tokens import token_hash

API_KEY_MARKER: Final = "mtl_"
API_KEY_PATTERN: Final = re.compile(r"^mtl_([a-z0-9]{8})_([A-Za-z0-9_-]{43})$")
PREFIX_ALPHABET: Final = string.ascii_lowercase + string.digits
PREFIX_LENGTH: Final = 8
SECRET_BYTES: Final = 32


@dataclass(frozen=True, slots=True)
class GeneratedApiKey:
    key: str
    prefix: str
    digest: bytes


def generate_api_key() -> GeneratedApiKey:
    label = "".join(secrets.choice(PREFIX_ALPHABET) for _ in range(PREFIX_LENGTH))
    prefix = f"{API_KEY_MARKER}{label}"
    key = f"{prefix}_{secrets.token_urlsafe(SECRET_BYTES)}"
    return GeneratedApiKey(key=key, prefix=prefix, digest=token_hash(key))


def is_api_key(token: str) -> bool:
    return token.startswith(API_KEY_MARKER)


def api_key_digest(token: str) -> bytes | None:
    if API_KEY_PATTERN.fullmatch(token) is None:
        return None
    return token_hash(token)
