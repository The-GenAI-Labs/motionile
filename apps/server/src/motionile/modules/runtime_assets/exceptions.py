from motionile.core.errors import ConflictError, NotFoundError, PayloadTooLargeError, ValidationAppError


class RuntimeAssetNotFoundError(NotFoundError):
    default_code = "runtime_asset_not_found"
    title = "Runtime asset not found"


class RuntimeAssetSlugTakenError(ConflictError):
    default_code = "runtime_asset_slug_taken"
    title = "Runtime asset slug already in use"


class RuntimeAssetUpdateEmptyError(ValidationAppError):
    default_code = "runtime_asset_update_empty"
    title = "Nothing to update"


class RuntimeAssetAttributionUnsupportedError(ConflictError):
    default_code = "runtime_asset_attribution_unsupported"
    title = "Assets that require attribution cannot be enabled"


class RuntimeAssetTooLargeError(PayloadTooLargeError):
    default_code = "runtime_asset_too_large"
    title = "Runtime asset too large"


class RuntimeAssetRejectedError(ValidationAppError):
    default_code = "runtime_asset_invalid"
    title = "Runtime asset rejected"


class RuntimeAssetPayloadTooLargeError(ValidationAppError):
    default_code = "runtime_assets_too_large"
    title = "Runtime assets exceed the per-render budget"


class RuntimeAssetIntegrityError(ValidationAppError):
    default_code = "runtime_asset_integrity"
    title = "Runtime asset bytes do not match their record"
