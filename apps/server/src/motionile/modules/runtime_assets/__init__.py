from motionile.modules.media import runtime_asset_sources
from motionile.modules.runtime_assets.catalog import (
    RuntimeAssetBody,
    RuntimeAssetCatalog,
    RuntimeAssetCatalogEntry,
    RuntimeAssetPayloads,
    enabled_runtime_assets,
)
from motionile.modules.runtime_assets.dependencies import (
    runtime_asset_catalog_for,
    runtime_asset_limits,
    runtime_asset_payloads_for,
    runtime_asset_seeder_for,
    runtime_asset_service_for,
)
from motionile.modules.runtime_assets.domain import RUNTIME_ASSET_KINDS, RuntimeAssetKind, RuntimeAssetLimits
from motionile.modules.runtime_assets.exceptions import (
    RuntimeAssetIntegrityError,
    RuntimeAssetNotFoundError,
    RuntimeAssetPayloadTooLargeError,
    RuntimeAssetRejectedError,
)
from motionile.modules.runtime_assets.models import RuntimeAsset
from motionile.modules.runtime_assets.router import runtime_assets_admin_router
from motionile.modules.runtime_assets.seeding import (
    RuntimeAssetSeed,
    RuntimeAssetSeeder,
    RuntimeAssetSeedError,
    SeedReport,
    load_seed_directory,
)
from motionile.modules.runtime_assets.service import RuntimeAssetService

runtime_asset_sources.register(RuntimeAssetPayloads)

__all__ = [
    "RUNTIME_ASSET_KINDS",
    "RuntimeAsset",
    "RuntimeAssetBody",
    "RuntimeAssetCatalog",
    "RuntimeAssetCatalogEntry",
    "RuntimeAssetIntegrityError",
    "RuntimeAssetKind",
    "RuntimeAssetLimits",
    "RuntimeAssetNotFoundError",
    "RuntimeAssetPayloadTooLargeError",
    "RuntimeAssetPayloads",
    "RuntimeAssetRejectedError",
    "RuntimeAssetSeed",
    "RuntimeAssetSeedError",
    "RuntimeAssetSeeder",
    "RuntimeAssetService",
    "SeedReport",
    "enabled_runtime_assets",
    "load_seed_directory",
    "runtime_asset_catalog_for",
    "runtime_asset_limits",
    "runtime_asset_payloads_for",
    "runtime_asset_seeder_for",
    "runtime_asset_service_for",
    "runtime_assets_admin_router",
]
