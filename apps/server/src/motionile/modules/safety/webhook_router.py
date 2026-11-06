from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Path, Request, status

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import NotFoundError, PayloadTooLargeError, problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.core.schemas import ResponseModel
from motionile.engine.safety.child_safety import MAX_CALLBACK_BYTES, verify_callback_signature
from motionile.modules.safety.factory import hive_inbox_for

CORRELATION_PATTERN: Final = r"^[A-Za-z0-9_-]{32,64}$"
SIGNATURE_PATTERN: Final = r"^[A-Za-z0-9_-]{43}$"

safety_webhook_router = APIRouter(
    prefix="/webhooks",
    tags=["webhooks"],
    dependencies=[Depends(rate_limit("webhooks.hive"))],
)


class HiveCallbackResponse(ResponseModel):
    outcome: Literal["accepted", "ignored"]


async def bounded_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_CALLBACK_BYTES:
        raise PayloadTooLargeError(code="hive_callback_too_large")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_CALLBACK_BYTES:
            raise PayloadTooLargeError(code="hive_callback_too_large")
        chunks.append(chunk)
    return b"".join(chunks)


@safety_webhook_router.post(
    "/safety/hive/{correlation_id}/{signature}",
    response_model=HiveCallbackResponse,
    status_code=status.HTTP_200_OK,
    summary="Receive the result of a child-safety scan from Hive on a single-use signed address",
    responses=problem_responses(status.HTTP_404_NOT_FOUND, status.HTTP_413_CONTENT_TOO_LARGE),
)
async def receive_hive_callback(
    correlation_id: Annotated[str, Path(min_length=32, max_length=64, pattern=CORRELATION_PATTERN)],
    signature: Annotated[str, Path(min_length=43, max_length=43, pattern=SIGNATURE_PATTERN)],
    request: Request,
    resources: ResourcesDep,
) -> HiveCallbackResponse:
    secret = resources.settings.safety.hive_callback_secret
    if secret is None or not verify_callback_signature(secret, correlation_id, signature):
        raise NotFoundError(code="hive_callback_unknown")
    body = await bounded_body(request)
    accepted = await hive_inbox_for(resources).deliver(correlation_id, body)
    return HiveCallbackResponse(outcome="accepted" if accepted else "ignored")
