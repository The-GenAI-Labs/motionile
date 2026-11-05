from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from motionile.core.dependencies import CursorCodecDep, DatabaseDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.moderation.dependencies import ModerationQueueDep, ModeratorDep, ReporterDep, ReportIntakeDep
from motionile.modules.moderation.schemas import (
    AccountLimitView,
    AdminReportDetail,
    AdminReportPage,
    AdminReportQuery,
    ApplyLimitsRequest,
    ReportActionRequest,
    ReportCreateRequest,
    ReportReceipt,
    ShareBlockView,
)

reports_router = APIRouter(prefix="/reports", tags=["reports"])
moderation_admin_router = APIRouter(
    prefix="/admin/moderation",
    tags=["admin-moderation"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
)
WRITE_LIMIT = [Depends(rate_limit("moderation.write"))]
ACTION_RESPONSES = problem_responses(
    status.HTTP_404_NOT_FOUND, status.HTTP_409_CONFLICT, status.HTTP_422_UNPROCESSABLE_CONTENT
)


@reports_router.post(
    "",
    response_model=ReportReceipt,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Report a shared video; signed-out reporters send a Turnstile token",
    dependencies=[Depends(rate_limit("reports.create"))],
    responses=problem_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_403_FORBIDDEN,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def create_report(
    body: ReportCreateRequest, reporter: ReporterDep, intake: ReportIntakeDep, database: DatabaseDep
) -> ReportReceipt:
    async with database.transaction() as session:
        return await intake.report(session, body, reporter)


@moderation_admin_router.get(
    "/reports",
    response_model=AdminReportPage,
    status_code=status.HTTP_200_OK,
    summary="List content reports, newest first, by status and reason",
    responses=problem_responses(status.HTTP_422_UNPROCESSABLE_CONTENT),
)
async def list_reports(
    query: Annotated[AdminReportQuery, Query()],
    moderator: ModeratorDep,
    queue: ModerationQueueDep,
    database: DatabaseDep,
    cursors: CursorCodecDep,
) -> AdminReportPage:
    async with database.transaction() as session:
        return await queue.page(session, moderator, query, cursors)


@moderation_admin_router.get(
    "/reports/{report_id}",
    response_model=AdminReportDetail,
    status_code=status.HTTP_200_OK,
    summary="Get a report with its shared video, its owner and the owner's earlier reports",
    responses=problem_responses(status.HTTP_404_NOT_FOUND),
)
async def get_report(
    report_id: UUID, moderator: ModeratorDep, queue: ModerationQueueDep, database: DatabaseDep
) -> AdminReportDetail:
    async with database.transaction() as session:
        return await queue.detail(session, moderator, report_id)


@moderation_admin_router.post(
    "/reports/{report_id}/disable-share-link",
    response_model=AdminReportDetail,
    status_code=status.HTTP_200_OK,
    summary="Disable the reported share link and close the report; the owner is told why",
    dependencies=WRITE_LIMIT,
    responses=ACTION_RESPONSES,
)
async def disable_share_link(
    report_id: UUID,
    moderator: ModeratorDep,
    queue: ModerationQueueDep,
    database: DatabaseDep,
    body: ReportActionRequest | None = None,
) -> AdminReportDetail:
    async with database.transaction() as session:
        return await queue.disable_share_link(session, moderator, report_id, body or ReportActionRequest())


@moderation_admin_router.post(
    "/reports/{report_id}/suspend-owner",
    response_model=AdminReportDetail,
    status_code=status.HTTP_200_OK,
    summary="Suspend the owner of the reported content and close the report; the owner is told why",
    dependencies=WRITE_LIMIT,
    responses=ACTION_RESPONSES,
)
async def suspend_owner(
    report_id: UUID,
    moderator: ModeratorDep,
    queue: ModerationQueueDep,
    database: DatabaseDep,
    body: ReportActionRequest | None = None,
) -> AdminReportDetail:
    async with database.transaction() as session:
        return await queue.suspend_owner(session, moderator, report_id, body or ReportActionRequest())


@moderation_admin_router.post(
    "/reports/{report_id}/apply-limits",
    response_model=AdminReportDetail,
    status_code=status.HTTP_200_OK,
    summary="Pause new videos for the owner for a number of hours and close the report",
    dependencies=WRITE_LIMIT,
    responses=ACTION_RESPONSES,
)
async def apply_limits(
    report_id: UUID,
    moderator: ModeratorDep,
    queue: ModerationQueueDep,
    database: DatabaseDep,
    body: ApplyLimitsRequest | None = None,
) -> AdminReportDetail:
    async with database.transaction() as session:
        return await queue.apply_limits(session, moderator, report_id, body or ApplyLimitsRequest())


@moderation_admin_router.post(
    "/reports/{report_id}/dismiss",
    response_model=AdminReportDetail,
    status_code=status.HTTP_200_OK,
    summary="Dismiss a report without action",
    dependencies=WRITE_LIMIT,
    responses=ACTION_RESPONSES,
)
async def dismiss_report(
    report_id: UUID,
    moderator: ModeratorDep,
    queue: ModerationQueueDep,
    database: DatabaseDep,
    body: ReportActionRequest | None = None,
) -> AdminReportDetail:
    async with database.transaction() as session:
        return await queue.dismiss(session, moderator, report_id, body or ReportActionRequest())


@moderation_admin_router.post(
    "/users/{user_id}/lift-limits",
    response_model=AccountLimitView,
    status_code=status.HTTP_200_OK,
    summary="Lift a temporary limit on new videos for a user",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(status.HTTP_404_NOT_FOUND),
)
async def lift_limits(
    user_id: UUID, moderator: ModeratorDep, queue: ModerationQueueDep, database: DatabaseDep
) -> AccountLimitView:
    async with database.transaction() as session:
        return await queue.lift_limits(session, moderator, user_id)


@moderation_admin_router.post(
    "/share-links/{share_link_id}/unblock",
    response_model=ShareBlockView,
    status_code=status.HTTP_200_OK,
    summary="Lift a moderator block on a share link; the link stays revoked if the owner revoked it",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(status.HTTP_404_NOT_FOUND),
)
async def unblock_share_link(
    share_link_id: UUID, moderator: ModeratorDep, queue: ModerationQueueDep, database: DatabaseDep
) -> ShareBlockView:
    async with database.transaction() as session:
        return await queue.unblock_share_link(session, moderator, share_link_id)
