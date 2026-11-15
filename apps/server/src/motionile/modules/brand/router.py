from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status

from motionile.core.dependencies import CursorCodecDep
from motionile.core.errors import problem_responses
from motionile.core.ratelimit.limiter import rate_limit
from motionile.modules.auth import enforce_csrf
from motionile.modules.brand.dependencies import (
    BrandPreviewServiceDep,
    BrandServiceDep,
    CurrentUserIdDep,
    PronunciationPreviewerDep,
)
from motionile.modules.brand.logo import LOGO_UPLOAD_OPENAPI, read_logo_upload
from motionile.modules.brand.schemas import (
    BrandFontList,
    BrandPreviewView,
    BrandProfileCreateRequest,
    BrandProfileListQuery,
    BrandProfilePage,
    BrandProfileUpdateRequest,
    BrandProfileView,
    ContrastReportView,
    PaletteCheckRequest,
    PaletteSuggestionView,
    PronunciationPreviewRequest,
    PronunciationPreviewView,
)

brand_router = APIRouter(
    prefix="/brand-profiles",
    tags=["brand"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401, 422),
)
brand_fonts_router = APIRouter(
    prefix="/brand/fonts",
    tags=["brand"],
    dependencies=[Depends(enforce_csrf), Depends(rate_limit("api.default"))],
    responses=problem_responses(401),
)
WRITE_LIMIT = [Depends(rate_limit("brand.write"))]
LOGO_LIMIT = [Depends(rate_limit("brand.logo"))]
PREVIEW_LIMIT = [Depends(rate_limit("brand.preview"))]
RENDER_PREVIEW_LIMIT = [Depends(rate_limit("brand.render_preview"))]


@brand_router.get(
    "",
    response_model=BrandProfilePage,
    status_code=status.HTTP_200_OK,
    summary="List your brand profiles, newest first",
)
async def list_brand_profiles(
    query: Annotated[BrandProfileListQuery, Query()],
    user_id: CurrentUserIdDep,
    service: BrandServiceDep,
    cursors: CursorCodecDep,
) -> BrandProfilePage:
    cursor = cursors.decode(query.cursor) if query.cursor else None
    listing = await service.list_profiles(user_id, cursor, query.limit)
    return BrandProfilePage(
        items=listing.items,
        next_cursor=cursors.encode(listing.next_cursor) if listing.next_cursor is not None else None,
    )


@brand_router.post(
    "",
    response_model=BrandProfileView,
    status_code=status.HTTP_201_CREATED,
    summary="Create a brand profile; your first profile becomes the default",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(409, 503),
)
async def create_brand_profile(
    body: BrandProfileCreateRequest, user_id: CurrentUserIdDep, service: BrandServiceDep
) -> BrandProfileView:
    return await service.create_profile(user_id, body)


@brand_router.post(
    "/palette-check",
    response_model=ContrastReportView,
    status_code=status.HTTP_200_OK,
    summary="Check a palette and caption style against WCAG 2.2 AA contrast",
)
async def check_brand_palette(
    body: PaletteCheckRequest, user_id: CurrentUserIdDep, service: BrandServiceDep
) -> ContrastReportView:
    del user_id
    return service.check_palette(body)


@brand_router.post(
    "/pronunciations/preview",
    response_model=PronunciationPreviewView,
    status_code=status.HTTP_200_OK,
    summary="Hear how a voice says a term with a pronunciation applied",
    dependencies=PREVIEW_LIMIT,
    responses=problem_responses(404, 503),
)
async def preview_brand_pronunciation(
    body: PronunciationPreviewRequest, user_id: CurrentUserIdDep, previewer: PronunciationPreviewerDep
) -> PronunciationPreviewView:
    return await previewer.preview(user_id, body)


@brand_router.get(
    "/{profile_id}",
    response_model=BrandProfileView,
    status_code=status.HTTP_200_OK,
    summary="Get one of your brand profiles",
    responses=problem_responses(404),
)
async def get_brand_profile(profile_id: UUID, user_id: CurrentUserIdDep, service: BrandServiceDep) -> BrandProfileView:
    return await service.get_profile(user_id, profile_id)


@brand_router.patch(
    "/{profile_id}",
    response_model=BrandProfileView,
    status_code=status.HTTP_200_OK,
    summary="Edit one of your brand profiles",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404, 409, 503),
)
async def update_brand_profile(
    profile_id: UUID, body: BrandProfileUpdateRequest, user_id: CurrentUserIdDep, service: BrandServiceDep
) -> BrandProfileView:
    return await service.update_profile(user_id, profile_id, body)


@brand_router.delete(
    "/{profile_id}",
    response_model=None,
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete one of your brand profiles and its logo",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404),
)
async def delete_brand_profile(profile_id: UUID, user_id: CurrentUserIdDep, service: BrandServiceDep) -> None:
    await service.delete_profile(user_id, profile_id)


@brand_router.post(
    "/{profile_id}/default",
    response_model=BrandProfileView,
    status_code=status.HTTP_200_OK,
    summary="Make a brand profile the default for new videos",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404),
)
async def set_default_brand_profile(
    profile_id: UUID, user_id: CurrentUserIdDep, service: BrandServiceDep
) -> BrandProfileView:
    return await service.set_default(user_id, profile_id)


@brand_router.put(
    "/{profile_id}/logo",
    response_model=BrandProfileView,
    status_code=status.HTTP_200_OK,
    summary="Upload a PNG or SVG logo; SVG is rebuilt from a safe subset",
    dependencies=LOGO_LIMIT,
    responses=problem_responses(404, 413, 503),
    openapi_extra=LOGO_UPLOAD_OPENAPI,
)
async def upload_brand_logo(
    profile_id: UUID, request: Request, user_id: CurrentUserIdDep, service: BrandServiceDep
) -> BrandProfileView:
    limit = await service.logo_limit(user_id, profile_id)
    data = await read_logo_upload(request, limit)
    return await service.upload_logo(user_id, profile_id, data)


@brand_router.delete(
    "/{profile_id}/logo",
    response_model=BrandProfileView,
    status_code=status.HTTP_200_OK,
    summary="Remove the logo; the watermark and logo intro are switched off",
    dependencies=WRITE_LIMIT,
    responses=problem_responses(404),
)
async def delete_brand_logo(profile_id: UUID, user_id: CurrentUserIdDep, service: BrandServiceDep) -> BrandProfileView:
    return await service.delete_logo(user_id, profile_id)


@brand_router.post(
    "/{profile_id}/palette-suggestion",
    response_model=PaletteSuggestionView,
    status_code=status.HTTP_200_OK,
    summary="Propose a WCAG-compliant palette from the profile's logo",
    dependencies=PREVIEW_LIMIT,
    responses=problem_responses(404),
)
async def suggest_brand_palette(
    profile_id: UUID, user_id: CurrentUserIdDep, service: BrandServiceDep
) -> PaletteSuggestionView:
    return await service.suggest_palette(user_id, profile_id)


@brand_router.post(
    "/{profile_id}/preview",
    response_model=BrandPreviewView,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Render free stills of the brand intro and end card for every aspect",
    dependencies=RENDER_PREVIEW_LIMIT,
    responses=problem_responses(404, 409),
)
async def request_brand_preview(
    profile_id: UUID, user_id: CurrentUserIdDep, previews: BrandPreviewServiceDep
) -> BrandPreviewView:
    return await previews.request(user_id, profile_id)


@brand_router.get(
    "/{profile_id}/preview",
    response_model=BrandPreviewView,
    status_code=status.HTTP_200_OK,
    summary="Get the latest preview of a brand profile with short-lived links to its stills",
    responses=problem_responses(404),
)
async def get_brand_preview(
    profile_id: UUID, user_id: CurrentUserIdDep, previews: BrandPreviewServiceDep
) -> BrandPreviewView:
    return await previews.status(user_id, profile_id)


@brand_fonts_router.get(
    "",
    response_model=BrandFontList,
    status_code=status.HTTP_200_OK,
    summary="List the fonts a brand profile can use",
)
async def list_brand_fonts(user_id: CurrentUserIdDep, service: BrandServiceDep) -> BrandFontList:
    del user_id
    return await service.list_fonts()
