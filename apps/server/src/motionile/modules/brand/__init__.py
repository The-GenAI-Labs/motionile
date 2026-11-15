from motionile.engine.brand.pronunciation import DictionaryLocator, PronunciationPlan
from motionile.modules.brand.admin_router import brand_admin_router
from motionile.modules.brand.dependencies import (
    BrandPreviewServiceDep,
    BrandServiceDep,
    brand_preview_service_for,
    brand_service_for,
)
from motionile.modules.brand.exceptions import (
    BrandFontUnavailableError,
    BrandLogoRequiredError,
    BrandPreviewNotFoundError,
    BrandPreviewPendingError,
    BrandPreviewUnavailableError,
    BrandProfileLimitError,
    BrandProfileNotFoundError,
    LogoInvalidError,
    PaletteContrastLowError,
    SvgUnsafeError,
)
from motionile.modules.brand.font_catalog import CATALOG, FontManifestError, manifest_path, parse_manifest, seed_rows
from motionile.modules.brand.hooks import register_hooks
from motionile.modules.brand.models import FONT_CATEGORIES, FONT_SCRIPTS, FONT_WEIGHTS, BrandFont, BrandProfile
from motionile.modules.brand.preview import BrandPreviewRenderer, BrandPreviewService
from motionile.modules.brand.repository import FontSeedRow, SqlBrandFontRepository
from motionile.modules.brand.router import brand_fonts_router, brand_router
from motionile.modules.brand.service import BrandService, ResolvedBrand

register_hooks()

__all__ = [
    "CATALOG",
    "FONT_CATEGORIES",
    "FONT_SCRIPTS",
    "FONT_WEIGHTS",
    "BrandFont",
    "BrandFontUnavailableError",
    "BrandLogoRequiredError",
    "BrandPreviewNotFoundError",
    "BrandPreviewPendingError",
    "BrandPreviewRenderer",
    "BrandPreviewService",
    "BrandPreviewServiceDep",
    "BrandPreviewUnavailableError",
    "BrandProfile",
    "BrandProfileLimitError",
    "BrandProfileNotFoundError",
    "BrandService",
    "BrandServiceDep",
    "DictionaryLocator",
    "FontManifestError",
    "FontSeedRow",
    "LogoInvalidError",
    "PaletteContrastLowError",
    "PronunciationPlan",
    "ResolvedBrand",
    "SqlBrandFontRepository",
    "SvgUnsafeError",
    "brand_admin_router",
    "brand_fonts_router",
    "brand_preview_service_for",
    "brand_router",
    "brand_service_for",
    "manifest_path",
    "parse_manifest",
    "seed_rows",
]
