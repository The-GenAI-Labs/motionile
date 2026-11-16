from dataclasses import dataclass
from typing import Any, Final

from fastapi import APIRouter, Depends, Request, status
from starlette.datastructures import UploadFile

from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.media.bounded_upload import (
    FORM_OVERHEAD_BYTES,
    FormLimits,
    file_upload_schema,
    forbidden,
    missing,
    multipart_body,
    parse_bounded_form,
    read_upload_part,
    unique_parts,
)
from motionile.modules.media.dependencies import CurrentUserIdDep
from motionile.modules.media.scene_media_dependencies import SceneUploadServiceDep
from motionile.modules.media.scene_media_exceptions import RightsAttestationRequiredError, SceneUploadTooLargeError
from motionile.modules.media.scene_media_schemas import SceneUploadView

FILE_FIELD: Final = "file"
RIGHTS_FIELD: Final = "rightsAttested"
UPLOAD_FIELDS: Final = frozenset({FILE_FIELD, RIGHTS_FIELD})
TRUE_VALUES: Final = frozenset({"true"})
UPLOAD_SCHEMA_NAME: Final = "Body_media_upload_scene_image"


@dataclass(frozen=True, slots=True)
class SceneUpload:
    data: bytes
    rights_attested: bool


def scene_upload_schema() -> dict[str, Any]:
    schema = file_upload_schema(UPLOAD_SCHEMA_NAME)
    schema["properties"] |= {
        RIGHTS_FIELD: {
            "type": "boolean",
            "title": "Rights attested",
            "description": "Must be true: you own the image or have the rights to use it in your videos",
        }
    }
    schema["required"] = [FILE_FIELD, RIGHTS_FIELD]
    return schema


SCENE_UPLOAD_OPENAPI: Final = multipart_body(UPLOAD_SCHEMA_NAME, scene_upload_schema())


def scene_form_limits(max_bytes: int) -> FormLimits:
    return FormLimits(max_bytes + FORM_OVERHEAD_BYTES, max_files=1, max_fields=2, max_field_bytes=max_bytes)


async def read_scene_upload(request: Request, max_bytes: int) -> SceneUpload:
    form = await parse_bounded_form(
        request, scene_form_limits(max_bytes), SceneUploadTooLargeError, required_field=FILE_FIELD
    )
    try:
        parts = unique_parts(form, UPLOAD_FIELDS)
        file = parts.get(FILE_FIELD)
        if file is None:
            raise missing(FILE_FIELD)
        if not isinstance(file, UploadFile):
            raise forbidden([FILE_FIELD])
        attested = parts.get(RIGHTS_FIELD)
        if isinstance(attested, UploadFile):
            raise forbidden([RIGHTS_FIELD])
        data = await read_upload_part(file, max_bytes, SceneUploadTooLargeError)
    finally:
        await form.close()
    rights = isinstance(attested, str) and attested.strip().lower() in TRUE_VALUES
    if not rights:
        raise RightsAttestationRequiredError
    return SceneUpload(data=data, rights_attested=rights)


scene_upload_router = APIRouter(
    prefix="/media/scene-uploads",
    tags=["media"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("media.upload"))],
    responses=problem_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_413_CONTENT_TOO_LARGE,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_503_SERVICE_UNAVAILABLE,
    ),
)


@scene_upload_router.put(
    "",
    response_model=SceneUploadView,
    status_code=status.HTTP_201_CREATED,
    summary="Upload your own scene image; it is scanned and needs a rights attestation",
    openapi_extra=SCENE_UPLOAD_OPENAPI,
)
async def upload_scene_image(
    request: Request, user_id: CurrentUserIdDep, service: SceneUploadServiceDep
) -> SceneUploadView:
    upload = await read_scene_upload(request, await service.upload_limit())
    return await service.upload(user_id, upload.data, rights_attested=upload.rights_attested)
