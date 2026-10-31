from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Final

from fastapi import Request
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from motionile.modules.knowledge.exceptions import UploadTooLargeError
from motionile.modules.knowledge.schemas import MAX_TITLE_FIELD, UploadFields
from motionile.modules.media import (
    FORM_OVERHEAD_BYTES,
    FormLimits,
    file_upload_schema,
    forbidden,
    invalid_fields,
    missing,
    multipart_body,
    parse_bounded_form,
    read_upload_part,
    unique_parts,
)

FILE_FIELD: Final = "file"
TITLE_FIELD: Final = "title"
UPLOAD_SCHEMA_NAME: Final = "Body_knowledge_upload_document"
UPLOAD_FIELDS: Final = frozenset({FILE_FIELD, TITLE_FIELD})


@dataclass(frozen=True, slots=True)
class DocumentUpload:
    content: bytes
    title: str | None


def upload_schema() -> dict[str, Any]:
    schema = file_upload_schema(UPLOAD_SCHEMA_NAME)
    schema["properties"][TITLE_FIELD] = {
        "anyOf": [{"maxLength": MAX_TITLE_FIELD, "minLength": 1, "type": "string"}, {"type": "null"}],
        "title": "Title",
    }
    return schema


DOCUMENT_UPLOAD_OPENAPI = multipart_body(UPLOAD_SCHEMA_NAME, upload_schema())


def filename_title(filename: str | None) -> str | None:
    if not filename:
        return None
    stem = PurePosixPath(filename.replace("\\", "/")).stem
    cleaned = " ".join("".join(char if char.isprintable() else " " for char in stem).split())
    return cleaned[:MAX_TITLE_FIELD] or None


async def read_document_upload(request: Request, max_bytes: int) -> DocumentUpload:
    limits = FormLimits(max_bytes + FORM_OVERHEAD_BYTES, max_files=2, max_fields=len(UPLOAD_FIELDS) + 2)
    form = await parse_bounded_form(request, limits, UploadTooLargeError, required_field=FILE_FIELD)
    try:
        parts = unique_parts(form, UPLOAD_FIELDS)
        file = parts.pop(FILE_FIELD, None)
        if not isinstance(file, UploadFile):
            raise missing(FILE_FIELD)
        misplaced = [name for name, value in parts.items() if isinstance(value, UploadFile)]
        if misplaced:
            raise forbidden(misplaced)
        text = {name: value for name, value in parts.items() if isinstance(value, str) and value != ""}
        try:
            fields = UploadFields.model_validate(text)
        except ValidationError as error:
            raise invalid_fields(error) from None
        content = await read_upload_part(file, max_bytes, UploadTooLargeError)
        title = fields.title or filename_title(file.filename)
    finally:
        await form.close()
    return DocumentUpload(content=content, title=title)
