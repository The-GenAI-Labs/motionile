from typing import Annotated, Final

from fastapi import APIRouter, Depends, Header, Request, status

from motionile.core.errors import PayloadTooLargeError, problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.notifications.dependencies import SesWebhookServiceDep
from motionile.modules.notifications.suppression_schemas import SesWebhookResponse

MESSAGE_TYPE_HEADER: Final = "x-amz-sns-message-type"
MAX_BODY_BYTES: Final = 256 * 1024

ses_webhook_router = APIRouter(
    prefix="/webhooks",
    tags=["webhooks"],
    dependencies=[Depends(rate_limit("webhooks.ses"))],
)


async def bounded_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise PayloadTooLargeError(code="sns_message_too_large")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise PayloadTooLargeError(code="sns_message_too_large")
        chunks.append(chunk)
    return b"".join(chunks)


@ses_webhook_router.post(
    "/ses",
    response_model=SesWebhookResponse,
    status_code=status.HTTP_200_OK,
    summary="Receive a signed Amazon SNS message with SES bounce and complaint events",
    responses=problem_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_403_FORBIDDEN,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_413_CONTENT_TOO_LARGE,
    ),
)
async def receive_ses_notification(
    request: Request,
    service: SesWebhookServiceDep,
    message_type: Annotated[str | None, Header(alias=MESSAGE_TYPE_HEADER, max_length=64)] = None,
) -> SesWebhookResponse:
    raw = await bounded_body(request)
    return SesWebhookResponse(outcome=await service.handle(raw, message_type))
