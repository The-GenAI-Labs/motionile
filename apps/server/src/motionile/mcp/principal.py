from dataclasses import dataclass
from typing import Any
from uuid import UUID

PRINCIPAL_SCOPE_KEY = "motionile.mcp.principal"


@dataclass(frozen=True)
class McpPrincipal:
    user_id: UUID
    scopes: frozenset[str]
    grant_id: UUID | None = None
    api_key_id: UUID | None = None
    client_id: str | None = None
    client_name: str | None = None
    daily_credit_limit: int | None = None

    @property
    def key(self) -> str:
        if self.grant_id is not None:
            return f"grant:{self.grant_id}"
        if self.api_key_id is not None:
            return f"key:{self.api_key_id}"
        return f"user:{self.user_id}"

    @property
    def kind(self) -> str:
        if self.grant_id is not None:
            return "grant"
        if self.api_key_id is not None:
            return "api_key"
        return "user"

    def allows(self, required: tuple[str, ...]) -> bool:
        return all(scope in self.scopes for scope in required)

    def to_record(self) -> dict[str, Any]:
        return {
            "userId": str(self.user_id),
            "scopes": sorted(self.scopes),
            "grantId": str(self.grant_id) if self.grant_id is not None else None,
            "apiKeyId": str(self.api_key_id) if self.api_key_id is not None else None,
            "clientId": self.client_id,
            "clientName": self.client_name,
            "dailyCreditLimit": self.daily_credit_limit,
        }

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> "McpPrincipal":
        grant = record.get("grantId")
        key = record.get("apiKeyId")
        limit = record.get("dailyCreditLimit")
        client_id = record.get("clientId")
        client_name = record.get("clientName")
        return cls(
            user_id=UUID(str(record["userId"])),
            scopes=frozenset(str(scope) for scope in record.get("scopes", [])),
            grant_id=UUID(str(grant)) if grant is not None else None,
            api_key_id=UUID(str(key)) if key is not None else None,
            client_id=str(client_id) if client_id is not None else None,
            client_name=str(client_name) if client_name is not None else None,
            daily_credit_limit=int(limit) if limit is not None else None,
        )

    def log_fields(self) -> dict[str, str | None]:
        return {
            "principal_kind": self.kind,
            "client_id": self.client_id,
            "grant_id": str(self.grant_id) if self.grant_id is not None else None,
            "api_key_id": str(self.api_key_id) if self.api_key_id is not None else None,
        }
