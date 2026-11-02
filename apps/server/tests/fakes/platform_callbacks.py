import base64
import hashlib
import hmac
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from pydantic import SecretStr
from tests.fakes.publishing import EPOCH, USER, PublishingWorld

from motionile.core.clock import FrozenClock
from motionile.core.ids import new_id
from motionile.modules.audit import AuditLogEntry
from motionile.modules.publishing.callbacks import CallbackSource, PlatformCallbackService
from motionile.modules.publishing.callbacks_repository import DELETION_ACTION
from motionile.modules.publishing.models import AccountCredential, ConnectedAccount

META_SECRET = SecretStr("meta-app-secret-for-tests")
THREADS_SECRET = SecretStr("threads-app-secret-for-tests")
WEB_ORIGIN = "https://app.motionile.test"
ASID = "1234567890"
SEALED_TOKEN = b"EAAB-secret-token-material-0123456789"


def b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def sign_request(payload: Mapping[str, object], secret: SecretStr, *, tamper: bool = False) -> str:
    encoded = b64url(json.dumps(payload).encode())
    signature = hmac.new(secret.get_secret_value().encode(), encoded.encode(), hashlib.sha256).digest()
    if tamper:
        signature = bytes([signature[0] ^ 1]) + signature[1:]
    return f"{b64url(signature)}.{encoded}"


def payload_for(user_id: str = ASID, *, issued_at: int | None = None, **extra: object) -> dict[str, object]:
    return {
        "algorithm": "HMAC-SHA256",
        "issued_at": issued_at if issued_at is not None else int(EPOCH.timestamp()),
        "user_id": user_id,
        **extra,
    }


class InMemoryCallbackStore:
    def __init__(self, world: PublishingWorld) -> None:
        self._world = world

    async def lock_accounts_of(self, platforms: Sequence[str], provider_user_id: str) -> list[ConnectedAccount]:
        return sorted(
            (
                account
                for account in self._world.accounts.values()
                if account.platform in platforms and account.provider_user_id == provider_user_id
            ),
            key=lambda account: account.id,
        )

    async def save_account(self, account: ConnectedAccount) -> None:
        account.updated_at = account.updated_at + timedelta(seconds=1)

    async def delete_credentials(self, account_id: UUID) -> bool:
        return self._world.credentials.pop(account_id, None) is not None

    async def find_deletion_entry(self, confirmation_code: str) -> AuditLogEntry | None:
        for event in reversed(self._world.audits):
            if event.action == DELETION_ACTION and event.target_id == confirmation_code:
                return AuditLogEntry(
                    action=event.action,
                    actor_type=event.actor_type.value,
                    target_type=event.target_type,
                    target_id=event.target_id,
                    metadata_=dict(event.metadata),
                    created_at=EPOCH,
                )
        return None


@dataclass
class CallbackHarness:
    world: PublishingWorld
    clock: FrozenClock
    service: PlatformCallbackService
    secrets: dict[CallbackSource, list[SecretStr]]


def make_callback_harness(
    world: PublishingWorld | None = None, *, secrets: dict[CallbackSource, list[SecretStr]] | None = None
) -> CallbackHarness:
    built_world = world or PublishingWorld()
    clock = FrozenClock(EPOCH)
    configured = (
        secrets
        if secrets is not None
        else {
            CallbackSource.META: [META_SECRET],
            CallbackSource.THREADS: [THREADS_SECRET],
        }
    )
    codes = iter(f"code{index:028d}" for index in range(1, 1000))
    service = PlatformCallbackService(
        transaction=built_world.transaction,
        store_factory=lambda _session: InMemoryCallbackStore(built_world),
        secrets_for=lambda source: configured.get(source, []),
        clock=clock,
        web_origin=WEB_ORIGIN,
        publish_event=lambda _session, event: built_world.events.append(event),
        audit=built_world.record_audit,
        new_code=lambda: next(codes),
    )
    return CallbackHarness(built_world, clock, service, configured)


def add_account(
    world: PublishingWorld,
    platform: str,
    *,
    provider_user_id: str | None = ASID,
    user_id: UUID = USER,
    status: str = "active",
) -> ConnectedAccount:
    account = ConnectedAccount(
        id=new_id(),
        user_id=user_id,
        platform=platform,
        external_account_id=f"{platform}-ext",
        provider_user_id=provider_user_id,
        account_type="page",
        handle=f"@{platform}",
        display_name=f"{platform} name",
        avatar_url="https://cdn.example/a.jpg",
        scopes=["a", "b"],
        status=status,
        token_expires_at=EPOCH + timedelta(days=30),
        last_error=None,
        refresh_failures=0,
        disconnected_at=EPOCH if status == "disconnected" else None,
        metadata_={"variant": "default", "category": "Software"},
        created_at=EPOCH,
        updated_at=EPOCH,
    )
    world.accounts[account.id] = account
    if status != "disconnected":
        world.credentials[account.id] = AccountCredential(
            connected_account_id=account.id, ciphertext=SEALED_TOKEN, nonce=b"n" * 12, key_version=1
        )
    return account
