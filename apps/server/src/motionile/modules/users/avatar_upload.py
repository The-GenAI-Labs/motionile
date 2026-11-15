from typing import Final

from fastapi import Request
from starlette.datastructures import UploadFile

from motionile.modules.media import (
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
from motionile.modules.users.exceptions import AvatarTooLargeError

FILE_FIELD: Final = "file"
UPLOAD_SCHEMA_NAME: Final = "Body_users_upload_avatar"
AVATAR_UPLOAD_OPENAPI: Final = multipart_body(UPLOAD_SCHEMA_NAME, file_upload_schema(UPLOAD_SCHEMA_NAME))


def avatar_form_limits(max_bytes: int) -> FormLimits:
    return FormLimits(max_bytes + FORM_OVERHEAD_BYTES, max_files=1, max_fields=1, max_field_bytes=max_bytes)


async def read_avatar_upload(request: Request, max_bytes: int) -> bytes:
    form = await parse_bounded_form(
        request, avatar_form_limits(max_bytes), AvatarTooLargeError, required_field=FILE_FIELD
    )
    try:
        file = unique_parts(form, {FILE_FIELD}).get(FILE_FIELD)
        if file is None:
            raise missing(FILE_FIELD)
        if not isinstance(file, UploadFile):
            raise forbidden([FILE_FIELD])
        return await read_upload_part(file, max_bytes, AvatarTooLargeError)
    finally:
        await form.close()
