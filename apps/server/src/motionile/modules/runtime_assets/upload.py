from typing import Any, Final

from fastapi import Request
from pydantic import ValidationError
from starlette.datastructures import UploadFile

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
from motionile.modules.runtime_assets.domain import RuntimeAssetLimits
from motionile.modules.runtime_assets.exceptions import RuntimeAssetTooLargeError
from motionile.modules.runtime_assets.schemas import RuntimeAssetFields
from motionile.modules.runtime_assets.service import RuntimeAssetUpload

FILE_FIELD: Final = "file"
PREVIEW_FIELD: Final = "preview"
FILE_FIELDS: Final = frozenset({FILE_FIELD, PREVIEW_FIELD})
TEXT_FIELDS: Final = frozenset(
    {
        "kind",
        "slug",
        "title",
        "description",
        "tags",
        "licence",
        "licenceUrl",
        "sourceUrl",
        "author",
        "attributionRequired",
    }
)
UPLOAD_FIELDS: Final = TEXT_FIELDS | FILE_FIELDS
UPLOAD_SCHEMA_NAME: Final = "Body_admin_runtime_assets_upload_runtime_asset"
TAG_SEPARATOR: Final = ","
TRUE_VALUES: Final = frozenset({"true"})
FALSE_VALUES: Final = frozenset({"false"})


def max_file_bytes(limits: RuntimeAssetLimits) -> int:
    return max(limits.max_asset_bytes, limits.max_lottie_bytes, limits.max_image_bytes)


def form_limits(limits: RuntimeAssetLimits) -> FormLimits:
    return FormLimits(
        max_file_bytes(limits) + limits.max_preview_bytes + FORM_OVERHEAD_BYTES,
        max_files=len(FILE_FIELDS),
        max_fields=len(TEXT_FIELDS) + len(FILE_FIELDS),
    )


def upload_schema() -> dict[str, Any]:
    schema = file_upload_schema(UPLOAD_SCHEMA_NAME)
    schema["properties"] |= {
        PREVIEW_FIELD: {"contentMediaType": "application/octet-stream", "title": "Preview", "type": "string"},
        "kind": {"enum": ["lottie", "gltf", "texture", "environment"], "title": "Kind", "type": "string"},
        "slug": {"maxLength": 64, "pattern": "^[a-z0-9]+(-[a-z0-9]+)*$", "title": "Slug", "type": "string"},
        "title": {"maxLength": 120, "minLength": 1, "title": "Title", "type": "string"},
        "description": {"maxLength": 500, "minLength": 1, "title": "Description", "type": "string"},
        "tags": {
            "description": "Comma-separated lowercase tags, at most 12",
            "maxLength": 420,
            "title": "Tags",
            "type": "string",
        },
        "licence": {"maxLength": 120, "minLength": 1, "title": "Licence", "type": "string"},
        "licenceUrl": {"maxLength": 2000, "minLength": 9, "title": "Licence URL", "type": "string"},
        "sourceUrl": {"maxLength": 2000, "minLength": 9, "title": "Source URL", "type": "string"},
        "author": {"maxLength": 120, "minLength": 1, "title": "Author", "type": "string"},
        "attributionRequired": {"default": False, "title": "Attribution required", "type": "boolean"},
    }
    schema["required"] = [
        FILE_FIELD,
        "kind",
        "slug",
        "title",
        "description",
        "licence",
        "licenceUrl",
        "sourceUrl",
        "author",
    ]
    return schema


RUNTIME_ASSET_UPLOAD_OPENAPI: Final = multipart_body(UPLOAD_SCHEMA_NAME, upload_schema())


def text_values(parts: dict[str, str | UploadFile]) -> dict[str, Any]:
    values: dict[str, Any] = {
        name: value for name, value in parts.items() if isinstance(value, str) and value != "" and name in TEXT_FIELDS
    }
    tags = values.pop("tags", None)
    values["tags"] = [tag.strip() for tag in tags.split(TAG_SEPARATOR) if tag.strip()] if tags else []
    flag = values.get("attributionRequired")
    if isinstance(flag, str) and flag.strip().lower() in TRUE_VALUES | FALSE_VALUES:
        values["attributionRequired"] = flag.strip().lower() in TRUE_VALUES
    return values


async def read_runtime_asset_upload(request: Request, limits: RuntimeAssetLimits) -> RuntimeAssetUpload:
    bounds = form_limits(limits)
    form = await parse_bounded_form(request, bounds, RuntimeAssetTooLargeError, required_field=FILE_FIELD)
    try:
        parts = unique_parts(form, UPLOAD_FIELDS)
        file = parts.pop(FILE_FIELD, None)
        preview = parts.pop(PREVIEW_FIELD, None)
        if not isinstance(file, UploadFile):
            raise missing(FILE_FIELD)
        if preview is not None and not isinstance(preview, UploadFile):
            raise forbidden([PREVIEW_FIELD])
        misplaced = [name for name, value in parts.items() if isinstance(value, UploadFile)]
        if misplaced:
            raise forbidden(misplaced)
        try:
            fields = RuntimeAssetFields.model_validate(text_values(parts))
        except ValidationError as error:
            raise invalid_fields(error) from None
        content = await read_upload_part(file, max_file_bytes(limits), RuntimeAssetTooLargeError)
        preview_bytes = (
            await read_upload_part(preview, limits.max_preview_bytes, RuntimeAssetTooLargeError)
            if preview is not None
            else None
        )
    finally:
        await form.close()
    return RuntimeAssetUpload(fields=fields, content=content, preview=preview_bytes or None)
