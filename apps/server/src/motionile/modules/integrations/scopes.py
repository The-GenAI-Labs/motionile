from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from motionile.modules.integrations.models import INTEGRATION_SCOPES, McpClient

OFFLINE_ACCESS: Final = "offline_access"
ALL_SCOPES: Final = frozenset(INTEGRATION_SCOPES)
SUPPORTED_SCOPES: Final = (*INTEGRATION_SCOPES, OFFLINE_ACCESS)
DEFAULT_SCOPES: Final = ("catalog:read", "skills:read", "videos:read", "credits:read")
MAX_SCOPE_PARAMETER_LENGTH: Final = 1024


@dataclass(frozen=True, slots=True)
class ScopeDescription:
    scope: str
    label: str
    description: str
    spends_credits: bool
    writes: bool


SCOPE_DESCRIPTIONS: Final[dict[str, ScopeDescription]] = {
    item.scope: item
    for item in (
        ScopeDescription(
            "catalog:read", "Browse topics", "See the categories and topics Motionile offers.", False, False
        ),
        ScopeDescription(
            "skills:read",
            "Read styles and skills",
            "See styles, your own skills and the authoring guide.",
            False,
            False,
        ),
        ScopeDescription("videos:read", "See your videos", "See your videos, storyboards and voices.", False, False),
        ScopeDescription(
            "videos:create",
            "Create videos",
            "Create, render and revise videos. This spends your credits, up to the daily limit you set.",
            True,
            True,
        ),
        ScopeDescription(
            "videos:manage",
            "Manage your videos",
            "Edit and approve storyboards, cancel and delete videos, and create or remove share links.",
            False,
            True,
        ),
        ScopeDescription("credits:read", "See your credits", "See your credit balance and estimates.", False, False),
        ScopeDescription(
            "knowledge:read", "See your knowledge sources", "List the documents and links you added.", False, False
        ),
        ScopeDescription(
            "knowledge:write", "Add knowledge sources", "Add web links to your knowledge sources.", False, True
        ),
        ScopeDescription("memory:read", "See your memories", "List your active memories.", False, False),
        ScopeDescription(
            "memory:write", "Propose memories", "Save memories when you ask, or propose them for approval.", False, True
        ),
        ScopeDescription(
            "publishing:read",
            "See your connected accounts",
            "See connected social accounts and the status of publications.",
            False,
            False,
        ),
        ScopeDescription(
            "publishing:write",
            "Draft and publish posts",
            "Draft posts and publish them after you confirm. Publishing spends your credits.",
            True,
            True,
        ),
        ScopeDescription(
            "studio:read",
            "See your Studio projects",
            "See your Studio projects, their timelines, media and exports.",
            False,
            False,
        ),
        ScopeDescription(
            "studio:write",
            "Edit and export Studio projects",
            "Edit Studio timelines and export them as videos. Exporting spends your credits, up to the daily limit.",
            True,
            True,
        ),
    )
}


class UnknownScopeError(ValueError):
    def __init__(self, scope: str) -> None:
        super().__init__(f"unknown scope {scope!r}")
        self.scope = scope


def canonical_scopes(scopes: Iterable[str]) -> tuple[str, ...]:
    chosen = set(scopes)
    unknown = sorted(chosen - set(INTEGRATION_SCOPES))
    if unknown:
        raise UnknownScopeError(unknown[0])
    return tuple(scope for scope in INTEGRATION_SCOPES if scope in chosen)


def parse_scope_parameter(value: str | None) -> tuple[str, ...]:
    if value is None or not value.strip():
        return DEFAULT_SCOPES
    if len(value) > MAX_SCOPE_PARAMETER_LENGTH:
        raise UnknownScopeError(value[:32])
    requested = [item for item in value.split(" ") if item]
    for item in requested:
        if item not in SUPPORTED_SCOPES:
            raise UnknownScopeError(item)
    scopes = canonical_scopes(item for item in requested if item != OFFLINE_ACCESS)
    return scopes or DEFAULT_SCOPES


def scope_string(scopes: Iterable[str]) -> str:
    return " ".join(canonical_scopes(scopes))


def ceiling_of(allowed_scopes: Iterable[str] | None) -> frozenset[str]:
    return ALL_SCOPES if allowed_scopes is None else frozenset(allowed_scopes) & ALL_SCOPES


def client_ceiling(client: McpClient) -> frozenset[str]:
    return ceiling_of(client.allowed_scopes)
