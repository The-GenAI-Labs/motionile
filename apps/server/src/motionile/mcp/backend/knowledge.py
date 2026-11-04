from datetime import datetime
from typing import Protocol
from uuid import UUID

from motionile.core.resources import Resources
from motionile.mcp.models.knowledge import SourceItem, SourceList
from motionile.mcp.models.memory import MemoryItem, MemoryList
from motionile.modules.knowledge import SourceFilter, knowledge_service_for
from motionile.modules.memory import MemoryCreateRequest, MemoryKind, MemoryStatus, memory_service_for


class SourceLike(Protocol):
    @property
    def id(self) -> UUID: ...
    @property
    def kind(self) -> str: ...
    @property
    def title(self) -> str | None: ...
    @property
    def uri(self) -> str | None: ...
    @property
    def status(self) -> str: ...
    @property
    def error_code(self) -> str | None: ...
    @property
    def chunk_count(self) -> int: ...
    @property
    def fetched_at(self) -> datetime | None: ...
    @property
    def created_at(self) -> datetime: ...


def source_item(view: SourceLike) -> SourceItem:
    return SourceItem(
        id=str(view.id),
        kind=view.kind,
        title=view.title,
        uri=view.uri,
        status=str(view.status),
        error_code=view.error_code,
        chunk_count=view.chunk_count,
        fetched_at=view.fetched_at.isoformat() if view.fetched_at is not None else None,
        created_at=view.created_at.isoformat(),
    )


class KnowledgeAdapter:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def page(self, user_id: UUID, status: str | None, cursor: str | None, limit: int) -> SourceList:
        codec = self._resources.cursor_codec
        listing = await knowledge_service_for(self._resources).list_sources(
            user_id, SourceFilter(None, status), codec.decode(cursor) if cursor else None, limit
        )
        return SourceList(
            sources=[source_item(item) for item in listing.items],
            next_cursor=codec.encode(listing.next_cursor) if listing.next_cursor is not None else None,
        )

    async def get(self, user_id: UUID, source_id: UUID) -> SourceItem:
        return source_item(await knowledge_service_for(self._resources).get_source(user_id, source_id))

    async def add_url(self, user_id: UUID, url: str) -> SourceItem:
        return source_item(await knowledge_service_for(self._resources).add_url(user_id, url))


class MemoryAdapter:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    async def active(self, user_id: UUID, kind: str | None, cursor: str | None, limit: int) -> MemoryList:
        codec = self._resources.cursor_codec
        listing = await memory_service_for(self._resources).list_memories(
            user_id,
            MemoryKind(kind) if kind is not None else None,
            MemoryStatus.ACTIVE,
            codec.decode(cursor) if cursor else None,
            limit,
        )
        return MemoryList(
            memories=[
                MemoryItem(
                    id=str(item.id),
                    kind=item.kind.value,
                    content=item.content,
                    status=item.status.value,
                    created_at=item.created_at.isoformat(),
                    last_used_at=item.last_used_at.isoformat() if item.last_used_at else None,
                )
                for item in listing.items
            ],
            next_cursor=codec.encode(listing.next_cursor) if listing.next_cursor is not None else None,
        )

    async def add(self, user_id: UUID, content: str, kind: str, *, proposed: bool) -> MemoryItem:
        view = await memory_service_for(self._resources).create_memory(
            user_id,
            MemoryCreateRequest(kind=MemoryKind(kind), content=content),
            status=MemoryStatus.PROPOSED if proposed else MemoryStatus.ACTIVE,
        )
        return MemoryItem(
            id=str(view.id),
            kind=view.kind.value,
            content=view.content,
            status=view.status.value,
            created_at=view.created_at.isoformat(),
            last_used_at=view.last_used_at.isoformat() if view.last_used_at else None,
        )
