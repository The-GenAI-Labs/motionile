from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from motionile.core.dependencies import CursorCodecDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.knowledge.dependencies import CurrentUserIdDep, DocumentUploadDep, KnowledgeServiceDep
from motionile.modules.knowledge.repository import SourceFilter
from motionile.modules.knowledge.schemas import (
    AddUrlRequest,
    PreviewQuery,
    SourceListQuery,
    SourcePage,
    SourcePreview,
    SourceView,
)
from motionile.modules.knowledge.upload import DOCUMENT_UPLOAD_OPENAPI

knowledge_router = APIRouter(
    prefix="/knowledge/sources",
    tags=["knowledge"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 404, 422),
)
WRITE_LIMIT = [Depends(rate_limit("knowledge.write"))]


@knowledge_router.get(
    "",
    response_model=SourcePage,
    status_code=status.HTTP_200_OK,
    summary="List your knowledge sources",
)
async def list_sources(
    query: Annotated[SourceListQuery, Query()],
    user_id: CurrentUserIdDep,
    service: KnowledgeServiceDep,
    cursors: CursorCodecDep,
) -> SourcePage:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    listing = await service.list_sources(user_id, SourceFilter(query.kind, query.status), cursor, query.limit)
    return SourcePage(
        items=listing.items,
        next_cursor=cursors.encode(listing.next_cursor) if listing.next_cursor is not None else None,
    )


@knowledge_router.post(
    "/urls",
    response_model=SourceView,
    status_code=status.HTTP_201_CREATED,
    summary="Add a web page as a knowledge source; it is read in the background",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409),
)
async def add_url_source(body: AddUrlRequest, user_id: CurrentUserIdDep, service: KnowledgeServiceDep) -> SourceView:
    return await service.add_url(user_id, body.url)


@knowledge_router.post(
    "/uploads",
    response_model=SourceView,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a PDF, Word, Markdown or text document as a knowledge source",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409, 413),
    openapi_extra=DOCUMENT_UPLOAD_OPENAPI,
)
async def upload_document_source(
    user_id: CurrentUserIdDep, upload: DocumentUploadDep, service: KnowledgeServiceDep
) -> SourceView:
    return await service.add_document(user_id, upload)


@knowledge_router.get(
    "/{source_id}",
    response_model=SourceView,
    status_code=status.HTTP_200_OK,
    summary="Get a knowledge source",
)
async def get_source(source_id: UUID, user_id: CurrentUserIdDep, service: KnowledgeServiceDep) -> SourceView:
    return await service.get_source(user_id, source_id)


@knowledge_router.get(
    "/{source_id}/preview",
    response_model=SourcePreview,
    status_code=status.HTTP_200_OK,
    summary="Read the extracted text of a ready source, a page of passages at a time",
    responses=problem_responses(409),
)
async def preview_source(
    source_id: UUID,
    query: Annotated[PreviewQuery, Query()],
    user_id: CurrentUserIdDep,
    service: KnowledgeServiceDep,
) -> SourcePreview:
    return await service.preview(user_id, source_id, query.offset, query.limit)


@knowledge_router.post(
    "/{source_id}/refresh",
    response_model=SourceView,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Fetch a web page source again; unchanged content is left as it is",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409),
)
async def refresh_source(source_id: UUID, user_id: CurrentUserIdDep, service: KnowledgeServiceDep) -> SourceView:
    return await service.refresh(user_id, source_id)


@knowledge_router.delete(
    "/{source_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a knowledge source with its passages and stored file",
    dependencies=WRITE_LIMIT,
)
async def delete_source(source_id: UUID, user_id: CurrentUserIdDep, service: KnowledgeServiceDep) -> None:
    await service.delete_source(user_id, source_id)
