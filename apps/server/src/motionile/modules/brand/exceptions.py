from motionile.core.errors import (
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    ServiceUnavailableError,
    ValidationAppError,
)


class BrandProfileNotFoundError(NotFoundError):
    default_code = "brand_profile_not_found"
    title = "Brand profile not found"


class BrandProfileLimitError(ConflictError):
    default_code = "brand_profile_limit"
    title = "Brand profile limit reached"


class BrandProfileNameTakenError(ConflictError):
    default_code = "brand_profile_name_taken"
    title = "A brand profile with this name already exists"


class BrandFontNotFoundError(NotFoundError):
    default_code = "brand_font_not_found"
    title = "Font not found"


class BrandFontUnavailableError(ValidationAppError):
    default_code = "font_unavailable"
    title = "The font is not available"


class BrandFontReservedNameError(ValidationAppError):
    default_code = "font_reserved_name"
    title = "A font with a Reserved Font Name cannot be offered as a subset"


class BrandFontUpdateEmptyError(ValidationAppError):
    default_code = "font_update_empty"
    title = "Nothing to change"


class PaletteContrastLowError(ValidationAppError):
    default_code = "palette_contrast_low"
    title = "The colours do not reach WCAG 2.2 AA contrast"


class BrandListTooLongError(ValidationAppError):
    default_code = "brand_list_too_long"
    title = "The list holds more entries than allowed"


class PronunciationDuplicateError(ValidationAppError):
    default_code = "pronunciation_duplicate"
    title = "A term has more than one pronunciation"


class BrandLogoRequiredError(ValidationAppError):
    default_code = "brand_logo_required"
    title = "The brand profile needs a logo first"


class LogoInvalidError(ValidationAppError):
    default_code = "logo_invalid"
    title = "The logo is not a usable PNG or SVG image"


class SvgUnsafeError(ValidationAppError):
    default_code = "svg_unsafe"
    title = "The SVG uses features that are not allowed"


class LogoTooLargeError(PayloadTooLargeError):
    default_code = "logo_too_large"
    title = "The logo file is too large"


class PronunciationPreviewUnavailableError(ServiceUnavailableError):
    default_code = "pronunciation_preview_unavailable"
    title = "The pronunciation preview could not be synthesized"


class BrandPreviewUnavailableError(ConflictError):
    default_code = "brand_preview_unavailable"
    title = "Turn on the intro or the end card to preview them"


class BrandPreviewNotFoundError(NotFoundError):
    default_code = "brand_preview_not_found"
    title = "No preview has been requested for this brand profile"


class BrandPreviewPendingError(ConflictError):
    default_code = "brand_preview_pending"
    title = "Another brand preview is still rendering"
