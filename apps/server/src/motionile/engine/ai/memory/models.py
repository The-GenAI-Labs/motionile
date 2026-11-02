from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

type MemoryKindName = Literal["preference", "fact", "episodic"]
type UserTextSource = Literal["query", "storyboard_edit", "revision", "feedback"]


@dataclass(frozen=True, slots=True)
class UserText:
    source: UserTextSource
    text: str


@dataclass(frozen=True, slots=True)
class RecalledMemory:
    id: UUID
    kind: MemoryKindName
    content: str
    token_count: int


@dataclass(frozen=True, slots=True)
class RecalledMemories:
    items: tuple[RecalledMemory, ...] = ()

    @property
    def total_tokens(self) -> int:
        return sum(item.token_count for item in self.items)

    @property
    def ids(self) -> tuple[UUID, ...]:
        return tuple(item.id for item in self.items)

    @classmethod
    def of(cls, items: Sequence[RecalledMemory]) -> "RecalledMemories":
        return cls(tuple(items))
