import hashlib
import hmac
import re
from typing import Final

from motionile.core.security.tokens import base64url

S256: Final = "S256"
CODE_VERIFIER_PATTERN: Final = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
CODE_CHALLENGE_PATTERN: Final = re.compile(r"^[A-Za-z0-9_-]{43}$")


def s256_challenge(verifier: str) -> str:
    return base64url(hashlib.sha256(verifier.encode("ascii")).digest())


def valid_challenge(challenge: str) -> bool:
    return CODE_CHALLENGE_PATTERN.fullmatch(challenge) is not None


def verifier_matches(verifier: str | None, challenge: str) -> bool:
    if verifier is None or CODE_VERIFIER_PATTERN.fullmatch(verifier) is None:
        return False
    return hmac.compare_digest(s256_challenge(verifier), challenge)
