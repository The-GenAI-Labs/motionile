import asyncio
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Final, Literal
from uuid import UUID

from fastapi import Request
from pydantic import Field, StringConstraints, ValidationError
from starlette.datastructures import UploadFile

from motionile.engine.ai.base import AiModel
from motionile.engine.brand.raster import (
    MAX_LOGO_SIDE,
    PNG_SIGNATURE,
    LogoImageError,
    LogoRenditions,
    png_renditions,
    svg_renditions,
)
from motionile.engine.brand.svg_sanitize import MAX_SVG_BYTES, SanitizedSvg, sanitize_svg
from motionile.engine.brand.svg_sanitize import SvgUnsafeError as EngineSvgUnsafeError
from motionile.modules.brand.exceptions import LogoInvalidError, LogoTooLargeError, SvgUnsafeError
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

type LogoFormat = Literal["png", "svg"]
type LogoVariantName = Literal["display", "thumbnail", "svg"]

FILE_FIELD: Final = "file"
UPLOAD_SCHEMA_NAME: Final = "Body_brand_upload_brand_logo"
PNG_MEDIA_TYPE: Final = "image/png"
SVG_MEDIA_TYPE: Final = "image/svg+xml"
PROCESSING_TIMEOUT_SECONDS: Final = 20.0
UTF8_BOM: Final = b"\xef\xbb\xbf"
XML_START: Final = b"<"
LOGO_UPLOAD_OPENAPI: Final = multipart_body(UPLOAD_SCHEMA_NAME, file_upload_schema(UPLOAD_SCHEMA_NAME))


class StoredLogoVariant(AiModel):
    asset_id: UUID
    key: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    content_type: Literal["image/png", "image/svg+xml"]
    width: Annotated[int, Field(ge=1, le=MAX_LOGO_SIDE)]
    height: Annotated[int, Field(ge=1, le=MAX_LOGO_SIDE)]


class StoredLogo(AiModel):
    format: LogoFormat
    source_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    variants: dict[LogoVariantName, StoredLogoVariant]

    @property
    def display(self) -> StoredLogoVariant:
        return self.variants["display"]

    @property
    def asset_ids(self) -> tuple[UUID, ...]:
        return tuple(variant.asset_id for variant in self.variants.values())


def stored_logo_of(raw: Mapping[str, Any]) -> StoredLogo | None:
    if not raw:
        return None
    try:
        logo = StoredLogo.model_validate(raw)
    except ValidationError:
        return None
    return logo if "display" in logo.variants and "thumbnail" in logo.variants else None


@dataclass(frozen=True, slots=True)
class ProcessedLogo:
    format: LogoFormat
    renditions: LogoRenditions
    svg: SanitizedSvg | None
    source_sha256: str


def sniff_format(data: bytes) -> LogoFormat:
    if data.startswith(PNG_SIGNATURE):
        return "png"
    if data.removeprefix(UTF8_BOM).lstrip().startswith(XML_START):
        return "svg"
    raise LogoInvalidError(extensions={"reason": "logo_type_unsupported"})


def media_type_of(logo_format: LogoFormat) -> str:
    return PNG_MEDIA_TYPE if logo_format == "png" else SVG_MEDIA_TYPE


def process_logo_sync(data: bytes, logo_format: LogoFormat) -> ProcessedLogo:
    try:
        if logo_format == "png":
            return ProcessedLogo("png", png_renditions(data), None, hashlib.sha256(data).hexdigest())
        if len(data) > MAX_SVG_BYTES:
            raise LogoTooLargeError(extensions={"maxBytes": MAX_SVG_BYTES})
        svg = sanitize_svg(data)
        return ProcessedLogo("svg", svg_renditions(svg), svg, svg.sha256)
    except EngineSvgUnsafeError as error:
        raise SvgUnsafeError(extensions={"reason": error.reason}) from None
    except LogoImageError as error:
        raise LogoInvalidError(extensions={"reason": error.reason}) from None


async def process_logo(data: bytes, logo_format: LogoFormat) -> ProcessedLogo:
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(process_logo_sync, data, logo_format), timeout=PROCESSING_TIMEOUT_SECONDS
        )
    except TimeoutError:
        raise LogoInvalidError(extensions={"reason": "logo_too_complex"}) from None


def form_limits(max_bytes: int) -> FormLimits:
    return FormLimits(max_bytes + FORM_OVERHEAD_BYTES, max_files=1, max_fields=1, max_field_bytes=max_bytes)


async def read_logo_upload(request: Request, max_bytes: int) -> bytes:
    form = await parse_bounded_form(request, form_limits(max_bytes), LogoTooLargeError, required_field=FILE_FIELD)
    try:
        parts = unique_parts(form, {FILE_FIELD})
        file = parts.get(FILE_FIELD)
        if file is None:
            raise missing(FILE_FIELD)
        if not isinstance(file, UploadFile):
            raise forbidden([FILE_FIELD])
        data = await read_upload_part(file, max_bytes, LogoTooLargeError)
    finally:
        await form.close()
    if not data:
        raise LogoInvalidError(extensions={"reason": "logo_empty"})
    return data
