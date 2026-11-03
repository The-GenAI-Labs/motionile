from typing import Annotated, Final
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Path, Request, status

from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.audit import context_from_request
from motionile.modules.publishing.callbacks import CallbackSource
from motionile.modules.publishing.callbacks_dependencies import CallbacksServiceDep
from motionile.modules.publishing.callbacks_schemas import (
    DeauthorizationReceipt,
    DeletionReceiptView,
    DeletionStatusView,
)
from motionile.modules.publishing.exceptions import SignedRequestMissingError, SignedRequestTooLargeError

SIGNED_REQUEST_FIELD: Final = "signed_request"
MAX_BODY_BYTES: Final = 16_384
NO_STORE: Final = {"Cache-Control": "no-store"}
CALLBACK_LIMIT = [Depends(rate_limit("publishing.callbacks"))]
STATUS_LIMIT = [Depends(rate_limit("publishing.callback_status"))]

callbacks_router = APIRouter(prefix="/publishing/callbacks", tags=["callbacks"])
SIGNED_REQUEST_RESPONSES = problem_responses(
    status.HTTP_400_BAD_REQUEST,
    status.HTTP_401_UNAUTHORIZED,
    status.HTTP_413_CONTENT_TOO_LARGE,
    status.HTTP_503_SERVICE_UNAVAILABLE,
)


async def read_signed_request(request: Request) -> str:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise SignedRequestTooLargeError
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BODY_BYTES:
            raise SignedRequestTooLargeError
    try:
        fields = parse_qs(body.decode("utf-8"), keep_blank_values=True, strict_parsing=False, max_num_fields=8)
    except (UnicodeDecodeError, ValueError):
        raise SignedRequestMissingError from None
    values = fields.get(SIGNED_REQUEST_FIELD, [])
    if len(values) != 1 or not values[0]:
        raise SignedRequestMissingError
    return values[0]


@callbacks_router.post(
    "/meta/deauthorize",
    response_model=DeauthorizationReceipt,
    status_code=status.HTTP_200_OK,
    summary="Receive the Meta deauthorize callback and revoke the matching connected accounts",
    dependencies=CALLBACK_LIMIT,
    responses=SIGNED_REQUEST_RESPONSES,
)
async def receive_meta_deauthorization(request: Request, service: CallbacksServiceDep) -> DeauthorizationReceipt:
    await service.deauthorize(CallbackSource.META, await read_signed_request(request), context_from_request(request))
    return DeauthorizationReceipt()


@callbacks_router.post(
    "/meta/data-deletion",
    response_model=DeletionReceiptView,
    status_code=status.HTTP_200_OK,
    summary="Receive the Meta data deletion request and answer with a confirmation code and status page",
    dependencies=CALLBACK_LIMIT,
    responses=SIGNED_REQUEST_RESPONSES,
)
async def receive_meta_data_deletion(request: Request, service: CallbacksServiceDep) -> DeletionReceiptView:
    receipt = await service.delete_data(
        CallbackSource.META, await read_signed_request(request), context_from_request(request)
    )
    return DeletionReceiptView(url=receipt.url, confirmation_code=receipt.confirmation_code)


@callbacks_router.post(
    "/threads/uninstall",
    response_model=DeauthorizationReceipt,
    status_code=status.HTTP_200_OK,
    summary="Receive the Threads uninstall callback and revoke the matching connected accounts",
    dependencies=CALLBACK_LIMIT,
    responses=SIGNED_REQUEST_RESPONSES,
)
async def receive_threads_uninstall(request: Request, service: CallbacksServiceDep) -> DeauthorizationReceipt:
    await service.deauthorize(CallbackSource.THREADS, await read_signed_request(request), context_from_request(request))
    return DeauthorizationReceipt()


@callbacks_router.post(
    "/threads/delete",
    response_model=DeletionReceiptView,
    status_code=status.HTTP_200_OK,
    summary="Receive the Threads delete callback and answer with a confirmation code and status page",
    dependencies=CALLBACK_LIMIT,
    responses=SIGNED_REQUEST_RESPONSES,
)
async def receive_threads_delete(request: Request, service: CallbacksServiceDep) -> DeletionReceiptView:
    receipt = await service.delete_data(
        CallbackSource.THREADS, await read_signed_request(request), context_from_request(request)
    )
    return DeletionReceiptView(url=receipt.url, confirmation_code=receipt.confirmation_code)


@callbacks_router.get(
    "/data-deletion/{confirmation_code}",
    response_model=DeletionStatusView,
    status_code=status.HTTP_200_OK,
    summary="Read the public status of a platform data deletion request by its confirmation code",
    dependencies=STATUS_LIMIT,
    responses=problem_responses(status.HTTP_404_NOT_FOUND),
)
async def read_deletion_status(
    confirmation_code: Annotated[str, Path(min_length=6, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")],
    service: CallbacksServiceDep,
) -> DeletionStatusView:
    found = await service.deletion_status(confirmation_code)
    return DeletionStatusView.model_validate(found, from_attributes=True)
