from dataclasses import dataclass, field
from typing import Final
from uuid import UUID

from motionile.core.security.encryption import EncryptedValue, KeyRing

TOTP_PURPOSE: Final = b"mfa_totp_secret"


def secret_associated_data(user_id: UUID) -> bytes:
    return TOTP_PURPOSE + b"\x00" + user_id.bytes


@dataclass(frozen=True, slots=True)
class SealedSecret:
    ciphertext: bytes = field(repr=False)
    nonce: bytes = field(repr=False)
    key_version: int


class MfaSecretVault:
    def __init__(self, key_ring: KeyRing) -> None:
        self._key_ring = key_ring

    def seal(self, user_id: UUID, secret: bytes) -> SealedSecret:
        encrypted = self._key_ring.encrypt(secret, associated_data=secret_associated_data(user_id))
        return SealedSecret(encrypted.ciphertext, encrypted.nonce, encrypted.key_version)

    def open(self, user_id: UUID, sealed: SealedSecret) -> bytes:
        value = EncryptedValue(ciphertext=sealed.ciphertext, nonce=sealed.nonce, key_version=sealed.key_version)
        return self._key_ring.decrypt(value, associated_data=secret_associated_data(user_id))

    def needs_rotation(self, sealed: SealedSecret) -> bool:
        return sealed.key_version != self._key_ring.active_version
