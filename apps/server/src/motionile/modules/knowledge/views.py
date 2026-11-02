from collections.abc import Sequence
from typing import Literal, cast

from motionile.modules.knowledge.domain import SourceStatus
from motionile.modules.knowledge.models import RagChunk, RagSource
from motionile.modules.knowledge.schemas import ChunkPreview, SourcePreview, SourceView


def source_view(source: RagSource) -> SourceView:
    return SourceView(
        id=source.id,
        kind=cast("Literal['url', 'document']", source.kind),
        title=source.title,
        uri=source.uri,
        status=SourceStatus(source.status),
        error_code=source.error_code,
        error=source.error,
        content_type=source.content_type,
        byte_size=source.byte_size,
        chunk_count=source.chunk_count,
        token_count=source.token_count,
        fetched_at=source.fetched_at,
        created_at=source.created_at,
        updated_at=source.updated_at,
    )


def preview_view(source: RagSource, chunks: Sequence[RagChunk], offset: int, limit: int) -> SourcePreview:
    shown = list(chunks[:limit])
    more = len(chunks) > limit and bool(shown)
    return SourcePreview(
        source_id=source.id,
        total_chunks=source.chunk_count,
        offset=offset,
        items=[
            ChunkPreview(
                position=chunk.position,
                heading=chunk.heading,
                text=chunk.content,
                token_count=chunk.token_count,
                flagged=chunk.flagged,
            )
            for chunk in shown
        ],
        next_offset=shown[-1].position + 1 if more else None,
    )
