import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, cast
from uuid import UUID

import orjson

from motionile.core.redis import RedisKeyBuilder
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.exceptions import CredentialsUnreadableError
from motionile.modules.publishing.oauth import StateStore
from motionile.modules.publishing.providers import AccountDraft, AccountIdentity
from motionile.modules.publishing.vault import CredentialVault, SealedCredentials, decode_tokens, encode_tokens

SELECTION_TTL = timedelta(minutes=10)
SELECTION_NAMESPACE = "publishing.selection"
SELECTION_BYTES = 24
MAX_SELECTION_ID_CHARS = 128


@dataclass(frozen=True, slots=True)
class PendingSelection:
    platform: Platform
    variant: str
    scopes: tuple[str, ...]
    drafts: tuple[AccountDraft, ...]


def draft_payload(draft: AccountDraft) -> dict[str, Any]:
    identity = draft.identity
    return {
        "external_id": identity.external_id,
        "handle": identity.handle,
        "display_name": identity.display_name,
        "avatar_url": identity.avatar_url,
        "account_type": identity.account_type,
        "metadata": dict(identity.metadata),
        "tokens": encode_tokens(draft.tokens).decode(),
    }


def draft_of(payload: dict[str, Any]) -> AccountDraft:
    identity = AccountIdentity(
        external_id=payload["external_id"],
        handle=payload["handle"],
        display_name=payload["display_name"],
        avatar_url=payload["avatar_url"],
        account_type=payload["account_type"],
        metadata=payload["metadata"],
    )
    return AccountDraft(identity=identity, tokens=decode_tokens(str(payload["tokens"]).encode()))


def b64(value: bytes) -> str:
    return base64.b64encode(value).decode()


class SelectionStore:
    def __init__(self, store: StateStore, keys: RedisKeyBuilder, vault: CredentialVault) -> None:
        self._store = store
        self._keys = keys
        self._vault = vault

    async def create(self, user_id: UUID, pending: PendingSelection) -> str:
        selection_id = secrets.token_urlsafe(SELECTION_BYTES)
        document = {
            "platform": pending.platform.value,
            "variant": pending.variant,
            "scopes": list(pending.scopes),
            "drafts": [draft_payload(draft) for draft in pending.drafts],
        }
        sealed = self._vault.seal_selection(selection_id, user_id, orjson.dumps(document))
        envelope = {"v": sealed.key_version, "n": b64(sealed.nonce), "c": b64(sealed.ciphertext)}
        await self._store.put(self._key(selection_id), orjson.dumps(envelope), SELECTION_TTL)
        return selection_id

    async def read(self, user_id: UUID, selection_id: str) -> PendingSelection | None:
        if len(selection_id) > MAX_SELECTION_ID_CHARS:
            return None
        return self._open(user_id, selection_id, await self._store.peek(self._key(selection_id)))

    async def take(self, user_id: UUID, selection_id: str) -> PendingSelection | None:
        if len(selection_id) > MAX_SELECTION_ID_CHARS:
            return None
        return self._open(user_id, selection_id, await self._store.take(self._key(selection_id)))

    def _open(self, user_id: UUID, selection_id: str, raw: bytes | None) -> PendingSelection | None:
        if raw is None:
            return None
        envelope = cast("dict[str, Any]", orjson.loads(raw))
        sealed = SealedCredentials(
            ciphertext=base64.b64decode(envelope["c"]),
            nonce=base64.b64decode(envelope["n"]),
            key_version=int(envelope["v"]),
        )
        try:
            plaintext = self._vault.open_selection(selection_id, user_id, sealed)
        except CredentialsUnreadableError:
            return None
        document = cast("dict[str, Any]", orjson.loads(plaintext))
        return PendingSelection(
            platform=Platform(document["platform"]),
            variant=str(document["variant"]),
            scopes=tuple(document["scopes"]),
            drafts=tuple(draft_of(item) for item in document["drafts"]),
        )

    def _key(self, selection_id: str) -> str:
        digest = hashlib.sha256(selection_id.encode()).hexdigest()
        return self._keys.key(SELECTION_NAMESPACE, digest)
