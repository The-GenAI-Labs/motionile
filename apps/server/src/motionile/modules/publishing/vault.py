from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

import orjson
from pydantic import SecretStr

from motionile.core.security.encryption import DecryptionError, EncryptedValue, KeyRing
from motionile.modules.publishing.exceptions import CredentialsUnreadableError
from motionile.modules.publishing.providers import TokenSet

SELECTION_PURPOSE = b"connection_selection"


@dataclass(frozen=True, slots=True)
class SealedCredentials:
    ciphertext: bytes
    nonce: bytes
    key_version: int


def encode_tokens(tokens: TokenSet) -> bytes:
    payload: dict[str, object] = {
        "access_token": tokens.access_token.get_secret_value(),
        "refresh_token": tokens.refresh_token.get_secret_value() if tokens.refresh_token is not None else None,
        "expires_at": tokens.expires_at.isoformat() if tokens.expires_at is not None else None,
        "scopes": list(tokens.scopes),
        "extra": dict(tokens.extra),
    }
    return orjson.dumps(payload)


def decode_tokens(raw: bytes) -> TokenSet:
    payload = cast("dict[str, object]", orjson.loads(raw))
    refresh = payload.get("refresh_token")
    expires = payload.get("expires_at")
    scopes = cast("list[str]", payload.get("scopes") or [])
    extra = cast("dict[str, str]", payload.get("extra") or {})
    return TokenSet(
        access_token=SecretStr(str(payload["access_token"])),
        refresh_token=SecretStr(str(refresh)) if refresh is not None else None,
        expires_at=datetime.fromisoformat(str(expires)).astimezone(UTC) if expires is not None else None,
        scopes=tuple(scopes),
        extra=extra,
    )


class CredentialVault:
    def __init__(self, key_ring: KeyRing) -> None:
        self._key_ring = key_ring

    @property
    def active_key_version(self) -> int:
        return self._key_ring.active_version

    def seal(self, account_id: UUID, tokens: TokenSet) -> SealedCredentials:
        encrypted = self._key_ring.encrypt(encode_tokens(tokens), associated_data=account_id.bytes)
        return SealedCredentials(encrypted.ciphertext, encrypted.nonce, encrypted.key_version)

    def open(self, account_id: UUID, sealed: SealedCredentials) -> TokenSet:
        return decode_tokens(self._decrypt(account_id.bytes, sealed))

    def needs_rotation(self, sealed: SealedCredentials) -> bool:
        return sealed.key_version != self._key_ring.active_version

    def rotate(self, account_id: UUID, sealed: SealedCredentials) -> SealedCredentials:
        return self.seal(account_id, self.open(account_id, sealed))

    def seal_selection(self, selection_id: str, user_id: UUID, plaintext: bytes) -> SealedCredentials:
        encrypted = self._key_ring.encrypt(plaintext, associated_data=selection_aad(selection_id, user_id))
        return SealedCredentials(encrypted.ciphertext, encrypted.nonce, encrypted.key_version)

    def open_selection(self, selection_id: str, user_id: UUID, sealed: SealedCredentials) -> bytes:
        return self._decrypt(selection_aad(selection_id, user_id), sealed)

    def _decrypt(self, associated_data: bytes, sealed: SealedCredentials) -> bytes:
        value = EncryptedValue(ciphertext=sealed.ciphertext, nonce=sealed.nonce, key_version=sealed.key_version)
        try:
            return self._key_ring.decrypt(value, associated_data=associated_data)
        except DecryptionError as error:
            raise CredentialsUnreadableError from error


def selection_aad(selection_id: str, user_id: UUID) -> bytes:
    return SELECTION_PURPOSE + b":" + user_id.bytes + selection_id.encode()
