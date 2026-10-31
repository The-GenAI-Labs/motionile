from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from motionile.core.dependencies import CursorCodecDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.memory.dependencies import CurrentUserIdDep, MemoryServiceDep
from motionile.modules.memory.schemas import (
    MemoryApproveRequest,
    MemoryClearedView,
    MemoryClearQuery,
    MemoryCreateRequest,
    MemoryListQuery,
    MemoryPage,
    MemorySummaryView,
    MemoryUpdateRequest,
    MemoryView,
)

memory_router = APIRouter(
    prefix="/memory",
    tags=["memory"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 422),
)
WRITE_LIMIT = [Depends(rate_limit("memory.write"))]


@memory_router.get(
    "",
    response_model=MemoryPage,
    status_code=status.HTTP_200_OK,
    summary="List your memories, optionally by kind and status",
)
async def list_memories(
    query: Annotated[MemoryListQuery, Query()],
    user_id: CurrentUserIdDep,
    service: MemoryServiceDep,
    cursors: CursorCodecDep,
) -> MemoryPage:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    listing = await service.list_memories(user_id, query.kind, query.status, cursor, query.limit)
    return MemoryPage(
        items=listing.items,
        next_cursor=cursors.encode(listing.next_cursor) if listing.next_cursor is not None else None,
    )


@memory_router.post(
    "",
    response_model=MemoryView,
    status_code=status.HTTP_201_CREATED,
    summary="Add a memory; it is active at once",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409),
)
async def create_memory(body: MemoryCreateRequest, user_id: CurrentUserIdDep, service: MemoryServiceDep) -> MemoryView:
    return await service.create_memory(user_id, body)


@memory_router.delete(
    "",
    response_model=MemoryClearedView,
    status_code=status.HTTP_200_OK,
    summary="Delete all your memories, or only those with one status",
    dependencies=WRITE_LIMIT,
)
async def clear_memories(
    query: Annotated[MemoryClearQuery, Query()], user_id: CurrentUserIdDep, service: MemoryServiceDep
) -> MemoryClearedView:
    return MemoryClearedView(deleted=await service.clear_memories(user_id, query.status))


@memory_router.get(
    "/summary",
    response_model=MemorySummaryView,
    status_code=status.HTTP_200_OK,
    summary="Count your memories by status and show whether memory is switched on",
)
async def get_memory_summary(user_id: CurrentUserIdDep, service: MemoryServiceDep) -> MemorySummaryView:
    return await service.summary(user_id)


@memory_router.get(
    "/{memory_id}",
    response_model=MemoryView,
    status_code=status.HTTP_200_OK,
    summary="Get one of your memories",
    responses=problem_responses(404),
)
async def get_memory(memory_id: UUID, user_id: CurrentUserIdDep, service: MemoryServiceDep) -> MemoryView:
    return await service.get_memory(user_id, memory_id)


@memory_router.patch(
    "/{memory_id}",
    response_model=MemoryView,
    status_code=status.HTTP_200_OK,
    summary="Edit the text or kind of one of your memories",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404, 409),
)
async def update_memory(
    memory_id: UUID, body: MemoryUpdateRequest, user_id: CurrentUserIdDep, service: MemoryServiceDep
) -> MemoryView:
    return await service.update_memory(user_id, memory_id, body)


@memory_router.delete(
    "/{memory_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete one of your memories",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404),
)
async def delete_memory(memory_id: UUID, user_id: CurrentUserIdDep, service: MemoryServiceDep) -> None:
    await service.delete_memory(user_id, memory_id)


@memory_router.post(
    "/{memory_id}/approve",
    response_model=MemoryView,
    status_code=status.HTTP_200_OK,
    summary="Approve a proposed memory, optionally with edited text",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404, 409),
)
async def approve_memory(
    memory_id: UUID,
    user_id: CurrentUserIdDep,
    service: MemoryServiceDep,
    body: MemoryApproveRequest | None = None,
) -> MemoryView:
    return await service.approve_memory(user_id, memory_id, body.content if body is not None else None)


@memory_router.post(
    "/{memory_id}/reject",
    response_model=MemoryView,
    status_code=status.HTTP_200_OK,
    summary="Reject a proposed memory so it is not proposed again",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404, 409),
)
async def reject_memory(memory_id: UUID, user_id: CurrentUserIdDep, service: MemoryServiceDep) -> MemoryView:
    return await service.reject_memory(user_id, memory_id)
