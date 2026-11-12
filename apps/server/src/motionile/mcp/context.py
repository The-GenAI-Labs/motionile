from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final
from uuid import UUID

from mcp_types import ClientCapabilities, ElicitRequest, ElicitResult
from mcp_types.version import MODERN_PROTOCOL_VERSIONS

from motionile.core.clock import Clock
from motionile.mcp.links import WebLinks
from motionile.mcp.ports import (
    AuditSink,
    Backends,
    KeyValue,
    MetricsSink,
    ReplayStore,
    SpendLedger,
    TextScreen,
    Throttle,
)
from motionile.mcp.principal import McpPrincipal

UI_EXTENSION: Final = "io.modelcontextprotocol/ui"


@dataclass(frozen=True)
class ClientProfile:
    protocol_version: str
    elicitation_form: bool = False
    apps: bool = False

    @property
    def modern(self) -> bool:
        return self.protocol_version in MODERN_PROTOCOL_VERSIONS

    @property
    def can_elicit(self) -> bool:
        return self.modern and self.elicitation_form

    @classmethod
    def of(cls, protocol_version: str, capabilities: ClientCapabilities | None) -> "ClientProfile":
        if capabilities is None:
            return cls(protocol_version)
        elicitation = capabilities.elicitation
        form = elicitation is not None and (elicitation.form is not None or elicitation.url is None)
        apps = UI_EXTENSION in (capabilities.extensions or {})
        return cls(protocol_version, elicitation_form=form, apps=apps)


@dataclass(frozen=True)
class NeedsInput:
    requests: dict[str, ElicitRequest]
    state: str


@dataclass(frozen=True)
class Runtime:
    backends: Backends
    spend: SpendLedger
    throttle: Throttle
    screen: TextScreen
    audit: AuditSink
    metrics: MetricsSink
    replays: ReplayStore
    store: KeyValue
    links: WebLinks
    clock: Clock


@dataclass(frozen=True)
class ToolContext:
    tool: str
    principal: McpPrincipal
    request_id: str
    client: ClientProfile
    runtime: Runtime
    raw_arguments: Mapping[str, Any] = field(default_factory=dict[str, Any])
    responses: Mapping[str, ElicitResult] | None = None
    request_state: str | None = None
    confirmed: bool = False

    @property
    def user_id(self) -> UUID:
        return self.principal.user_id
