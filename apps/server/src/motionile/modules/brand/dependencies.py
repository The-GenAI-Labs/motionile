from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import Depends

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import UnauthorizedError
from motionile.core.resources import Resources
from motionile.modules.auth import CurrentPrincipalDep
from motionile.modules.brand.factory import build_brand_service, build_preview_service, safety_factory
from motionile.modules.brand.font_admin import BrandFontAdmin
from motionile.modules.brand.preview import BrandPreviewService
from motionile.modules.brand.pronunciation_preview import PreviewDeps, PronunciationPreviewer
from motionile.modules.brand.repository import SqlBrandFontRepository, SqlBrandProfileRepository
from motionile.modules.brand.service import BrandService
from motionile.modules.brand.tasks import defer_archive, defer_preview, defer_sync
from motionile.modules.media import speech_for
from motionile.modules.voices import VoiceLookupImpl


def brand_service_for(resources: Resources) -> BrandService:
    return build_brand_service(resources, defer_sync, defer_archive)


def get_brand_service(resources: ResourcesDep) -> BrandService:
    return brand_service_for(resources)


def brand_preview_service_for(resources: Resources) -> BrandPreviewService:
    return build_preview_service(resources, brand_service_for(resources), defer_preview)


def get_brand_preview_service(resources: ResourcesDep) -> BrandPreviewService:
    return brand_preview_service_for(resources)


def get_font_admin(resources: ResourcesDep) -> BrandFontAdmin:
    return BrandFontAdmin(resources.database.transaction, SqlBrandFontRepository, SqlBrandProfileRepository)


def get_pronunciation_previewer(resources: ResourcesDep) -> PronunciationPreviewer:
    return PronunciationPreviewer(
        PreviewDeps(
            transaction=resources.database.transaction,
            safety=safety_factory(resources),
            voices=VoiceLookupImpl(),
            speech=speech_for(resources),
            storage=resources.storage,
            clock=resources.clock,
            url_ttl=timedelta(seconds=resources.settings.media.signed_url_ttl_seconds),
        )
    )


def get_current_user_id(principal: CurrentPrincipalDep) -> UUID:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return principal.user_id


BrandServiceDep = Annotated[BrandService, Depends(get_brand_service)]
BrandPreviewServiceDep = Annotated[BrandPreviewService, Depends(get_brand_preview_service)]
BrandFontAdminDep = Annotated[BrandFontAdmin, Depends(get_font_admin)]
PronunciationPreviewerDep = Annotated[PronunciationPreviewer, Depends(get_pronunciation_previewer)]
CurrentUserIdDep = Annotated[UUID, Depends(get_current_user_id)]
