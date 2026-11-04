import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Final

from mcp_types import Tool
from pydantic import JsonValue, TypeAdapter

from motionile.mcp.prompts import PROMPTS, PromptSpec
from motionile.mcp.registry import AnyTool, ToolRegistry
from motionile.mcp.scopes import TOOL_SCOPES
from motionile.mcp.tools import tool_registry

LABEL_PREFIX: Final = "tools-"
FINGERPRINT_CHARS: Final = 8
MAX_CREDITS_FIELD: Final = "maxCredits"
IDEMPOTENCY_FIELD: Final = "idempotencyKey"
SPENDING_FIELDS: Final = (MAX_CREDITS_FIELD, IDEMPOTENCY_FIELD)
DEFAULT_READ_ONLY: Final = False
DEFAULT_DESTRUCTIVE: Final = True
DEFAULT_IDEMPOTENT: Final = False
DEFAULT_OPEN_WORLD: Final = True

type JsonObject = dict[str, JsonValue]

OBJECT_ADAPTER: TypeAdapter[JsonObject] = TypeAdapter(JsonObject)


@dataclass(frozen=True, slots=True)
class ToolHints:
    title: str | None
    read_only: bool | None
    destructive: bool | None
    idempotent: bool | None
    open_world: bool | None

    @property
    def explicit(self) -> bool:
        return all(
            value is not None
            for value in (self.title, self.read_only, self.destructive, self.idempotent, self.open_world)
        )


@dataclass(frozen=True, slots=True)
class ToolCard:
    name: str
    title: str
    description: str
    input_schema: JsonObject
    hints: ToolHints
    confirmable: bool
    rate_policies: tuple[str, ...]

    @property
    def properties(self) -> tuple[str, ...]:
        raw = self.input_schema.get("properties")
        return tuple(raw) if isinstance(raw, dict) else ()

    @property
    def required(self) -> tuple[str, ...]:
        raw = self.input_schema.get("required")
        return tuple(item for item in raw if isinstance(item, str)) if isinstance(raw, list) else ()

    @property
    def read_only(self) -> bool:
        return DEFAULT_READ_ONLY if self.hints.read_only is None else self.hints.read_only

    @property
    def destructive(self) -> bool:
        if self.read_only:
            return False
        return DEFAULT_DESTRUCTIVE if self.hints.destructive is None else self.hints.destructive

    @property
    def idempotent(self) -> bool:
        return DEFAULT_IDEMPOTENT if self.hints.idempotent is None else self.hints.idempotent

    @property
    def open_world(self) -> bool:
        return DEFAULT_OPEN_WORLD if self.hints.open_world is None else self.hints.open_world

    @property
    def spending(self) -> bool:
        return MAX_CREDITS_FIELD in self.properties

    @property
    def guarded(self) -> bool:
        if self.read_only:
            return False
        return self.spending or self.destructive or self.open_world or self.confirmable

    def listing(self) -> JsonObject:
        annotations: JsonObject = {
            "title": self.hints.title,
            "readOnlyHint": self.hints.read_only,
            "destructiveHint": self.hints.destructive,
            "idempotentHint": self.hints.idempotent,
            "openWorldHint": self.hints.open_world,
        }
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {key: value for key, value in annotations.items() if value is not None},
        }


def card_of(spec: AnyTool) -> ToolCard:
    tool: Tool = spec.definition()
    annotations = tool.annotations
    hints = ToolHints(
        title=annotations.title if annotations is not None else None,
        read_only=annotations.read_only_hint if annotations is not None else None,
        destructive=annotations.destructive_hint if annotations is not None else None,
        idempotent=annotations.idempotent_hint if annotations is not None else None,
        open_world=annotations.open_world_hint if annotations is not None else None,
    )
    return ToolCard(
        name=tool.name,
        title=tool.title or "",
        description=tool.description or "",
        input_schema=OBJECT_ADAPTER.validate_python(tool.input_schema),
        hints=hints,
        confirmable=spec.confirmable,
        rate_policies=tuple(spec.rate_policies),
    )


def canonical(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class Catalogue:
    cards: tuple[ToolCard, ...]
    prompts: tuple[PromptSpec, ...]
    scoped_names: frozenset[str]

    @property
    def names(self) -> frozenset[str]:
        return frozenset(card.name for card in self.cards)

    def card(self, name: str) -> ToolCard | None:
        return next((card for card in self.cards if card.name == name), None)

    def require(self, name: str) -> ToolCard:
        card = self.card(name)
        if card is None:
            raise KeyError(name)
        return card

    @property
    def guarded(self) -> frozenset[str]:
        return frozenset(card.name for card in self.cards if card.guarded)

    @property
    def spending(self) -> frozenset[str]:
        return frozenset(card.name for card in self.cards if card.spending)

    @property
    def read_only(self) -> frozenset[str]:
        return frozenset(card.name for card in self.cards if card.read_only)

    def listing_text(self) -> str:
        return canonical([card.listing() for card in self.cards])

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.listing_text().encode("utf-8")).hexdigest()[:FINGERPRINT_CHARS]

    @property
    def label(self) -> str:
        return f"{LABEL_PREFIX}{self.fingerprint}"

    def unknown(self, names: Iterable[str]) -> list[str]:
        known = self.names
        return sorted({name for name in names if name not in known})


def catalogue_of(
    registry: ToolRegistry,
    prompts: Sequence[PromptSpec] = PROMPTS,
    scopes: Mapping[str, tuple[str, ...]] = TOOL_SCOPES,
) -> Catalogue:
    return Catalogue(
        cards=tuple(card_of(spec) for spec in registry.tools),
        prompts=tuple(prompts),
        scoped_names=frozenset(scopes),
    )


@cache
def load_catalogue() -> Catalogue:
    return catalogue_of(tool_registry())
