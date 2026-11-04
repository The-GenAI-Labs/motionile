from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from motionile.core.dependencies import CursorCodecDep, DatabaseDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.support.dependencies import (
    ContactOriginDep,
    ContactServiceDep,
    SupportAgentDep,
    SupportInboxDep,
)
from motionile.modules.support.schemas import (
    ContactCreateRequest,
    ContactMessageDetail,
    ContactMessagePage,
    ContactMessageQuery,
    ContactReceipt,
    ContactStatusRequest,
)

contact_router = APIRouter(prefix="/contact", tags=["support"])
support_admin_router = APIRouter(
    prefix="/admin/support/messages",
    tags=["admin-support"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
)


@contact_router.post(
    "",
    response_model=ContactReceipt,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Send a message to Motionile support; a Turnstile token is required",
    dependencies=[Depends(rate_limit("contact.create"))],
    responses=problem_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_403_FORBIDDEN,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def create_contact_message(
    body: ContactCreateRequest, origin: ContactOriginDep, service: ContactServiceDep, database: DatabaseDep
) -> ContactReceipt:
    async with database.transaction() as session:
        return await service.submit(session, body, origin)


@support_admin_router.get(
    "",
    response_model=ContactMessagePage,
    status_code=status.HTTP_200_OK,
    summary="List contact form messages, newest first, by status",
    responses=problem_responses(status.HTTP_422_UNPROCESSABLE_CONTENT),
)
async def list_contact_messages(
    query: Annotated[ContactMessageQuery, Query()],
    agent: SupportAgentDep,
    inbox: SupportInboxDep,
    database: DatabaseDep,
    cursors: CursorCodecDep,
) -> ContactMessagePage:
    async with database.transaction() as session:
        return await inbox.page(session, agent, query, cursors)


@support_admin_router.get(
    "/{message_id}",
    response_model=ContactMessageDetail,
    status_code=status.HTTP_200_OK,
    summary="Read one contact form message",
    responses=problem_responses(status.HTTP_404_NOT_FOUND),
)
async def get_contact_message(
    message_id: UUID, agent: SupportAgentDep, inbox: SupportInboxDep, database: DatabaseDep
) -> ContactMessageDetail:
    async with database.transaction() as session:
        return await inbox.detail(session, agent, message_id)


@support_admin_router.post(
    "/{message_id}/status",
    response_model=ContactMessageDetail,
    status_code=status.HTTP_200_OK,
    summary="Mark a contact form message as handled or spam",
    dependencies=[Depends(rate_limit("support.write"))],
    responses=problem_responses(
        status.HTTP_404_NOT_FOUND, status.HTTP_409_CONFLICT, status.HTTP_422_UNPROCESSABLE_CONTENT
    ),
)
async def mark_contact_message(
    message_id: UUID,
    body: ContactStatusRequest,
    agent: SupportAgentDep,
    inbox: SupportInboxDep,
    database: DatabaseDep,
) -> ContactMessageDetail:
    async with database.transaction() as session:
        return await inbox.mark(session, agent, message_id, body)
