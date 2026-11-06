from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from motionile.core.dependencies import CursorCodecDep, DatabaseDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.safety.dependencies import ReviewerDep, SafetyAdminDep, SettingsEditorDep
from motionile.modules.safety.schemas import (
    ReviewResolutionRequest,
    SafetyReviewDetail,
    SafetyReviewPage,
    SafetyReviewQuery,
    SafetySettingsUpdate,
    SafetySettingsView,
    SafetyStatistics,
    SafetyStatisticsQuery,
)

safety_admin_router = APIRouter(
    prefix="/admin/safety",
    tags=["admin-safety"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("safety.review"))],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN, status.HTTP_429_TOO_MANY_REQUESTS
    ),
)
RESOLUTION_RESPONSES = problem_responses(
    status.HTTP_404_NOT_FOUND, status.HTTP_409_CONFLICT, status.HTTP_422_UNPROCESSABLE_CONTENT
)


@safety_admin_router.get(
    "/reviews",
    response_model=SafetyReviewPage,
    status_code=status.HTTP_200_OK,
    summary="List safety reviews, newest first, by status, check and subject type",
    responses=problem_responses(status.HTTP_422_UNPROCESSABLE_CONTENT),
)
async def list_safety_reviews(
    query: Annotated[SafetyReviewQuery, Query()],
    reviewer: ReviewerDep,
    admin: SafetyAdminDep,
    database: DatabaseDep,
    cursors: CursorCodecDep,
) -> SafetyReviewPage:
    del reviewer
    async with database.transaction() as session:
        return await admin.page(session, query, cursors)


@safety_admin_router.get(
    "/reviews/{review_id}",
    response_model=SafetyReviewDetail,
    status_code=status.HTTP_200_OK,
    summary="Get a safety review with its scores and the user's safety history; restricted reviews carry no content",
    responses=problem_responses(status.HTTP_404_NOT_FOUND),
)
async def get_safety_review(
    review_id: UUID, reviewer: ReviewerDep, admin: SafetyAdminDep, database: DatabaseDep
) -> SafetyReviewDetail:
    async with database.transaction() as session:
        return await admin.detail(session, reviewer, review_id)


@safety_admin_router.post(
    "/reviews/{review_id}/approve",
    response_model=SafetyReviewDetail,
    status_code=status.HTTP_200_OK,
    summary="Approve held content; the action it guards continues",
    responses=RESOLUTION_RESPONSES,
)
async def approve_safety_review(
    review_id: UUID,
    reviewer: ReviewerDep,
    admin: SafetyAdminDep,
    database: DatabaseDep,
    body: ReviewResolutionRequest | None = None,
) -> SafetyReviewDetail:
    notes = body.notes if body is not None else None
    async with database.transaction() as session:
        return await admin.resolve(session, reviewer, review_id, approve=True, notes=notes)


@safety_admin_router.post(
    "/reviews/{review_id}/reject",
    response_model=SafetyReviewDetail,
    status_code=status.HTTP_200_OK,
    summary="Reject held content; the action it guards is refused or the content stays excluded",
    responses=RESOLUTION_RESPONSES,
)
async def reject_safety_review(
    review_id: UUID,
    reviewer: ReviewerDep,
    admin: SafetyAdminDep,
    database: DatabaseDep,
    body: ReviewResolutionRequest | None = None,
) -> SafetyReviewDetail:
    notes = body.notes if body is not None else None
    async with database.transaction() as session:
        return await admin.resolve(session, reviewer, review_id, approve=False, notes=notes)


@safety_admin_router.get(
    "/statistics",
    response_model=SafetyStatistics,
    status_code=status.HTTP_200_OK,
    summary="Count safety checks by check, decision and category over the last days",
    responses=problem_responses(status.HTTP_422_UNPROCESSABLE_CONTENT),
)
async def get_safety_statistics(
    query: Annotated[SafetyStatisticsQuery, Query()],
    reviewer: ReviewerDep,
    admin: SafetyAdminDep,
    database: DatabaseDep,
) -> SafetyStatistics:
    del reviewer
    async with database.transaction() as session:
        return await admin.statistics(session, query.days)


@safety_admin_router.get(
    "/settings",
    response_model=SafetySettingsView,
    status_code=status.HTTP_200_OK,
    summary="Get moderation thresholds, fail-closed switches, the injection classifier and the providers",
)
async def get_safety_settings(
    editor: SettingsEditorDep, admin: SafetyAdminDep, database: DatabaseDep
) -> SafetySettingsView:
    del editor
    async with database.transaction() as session:
        return await admin.settings_view(session)


@safety_admin_router.patch(
    "/settings",
    response_model=SafetySettingsView,
    status_code=status.HTTP_200_OK,
    summary="Change safety settings; each value carries the version it replaces",
    responses=problem_responses(
        status.HTTP_404_NOT_FOUND, status.HTTP_409_CONFLICT, status.HTTP_422_UNPROCESSABLE_CONTENT
    ),
)
async def update_safety_settings(
    body: SafetySettingsUpdate, editor: SettingsEditorDep, admin: SafetyAdminDep, database: DatabaseDep
) -> SafetySettingsView:
    async with database.transaction() as session:
        return await admin.update_settings(session, editor, body)
