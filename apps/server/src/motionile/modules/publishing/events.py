from typing import ClassVar
from uuid import UUID

from motionile.core.events import DomainEvent


class AccountNeedsReconnect(DomainEvent):
    name: ClassVar[str] = "publishing.account_needs_reconnect"
    user_id: UUID
    account_id: UUID
    platform: str
    status: str
