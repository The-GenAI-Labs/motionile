from dataclasses import replace
from datetime import timedelta
from typing import Annotated

from fastapi import Depends

from motionile.core.dependencies import ResourcesDep
from motionile.core.resources import Resources
from motionile.modules.runtime_assets.catalog import RuntimeAssetCatalog, RuntimeAssetPayloads
from motionile.modules.runtime_assets.domain import RuntimeAssetLimits
from motionile.modules.runtime_assets.repository import SqlRuntimeAssetRepository
from motionile.modules.runtime_assets.screening import SafetyRuntimeAssetScreen
from motionile.modules.runtime_assets.seeding import RuntimeAssetSeeder
from motionile.modules.runtime_assets.service import RuntimeAssetDeps, RuntimeAssetService


def runtime_asset_limits(resources: Resources) -> RuntimeAssetLimits:
    defaults = RuntimeAssetLimits()
    ceiling = resources.settings.render.max_runtime_asset_bytes
    return replace(
        defaults,
        max_asset_bytes=min(defaults.max_asset_bytes, ceiling),
        max_lottie_bytes=min(defaults.max_lottie_bytes, ceiling),
        max_image_bytes=min(defaults.max_image_bytes, ceiling),
    )


def runtime_asset_service_for(resources: Resources) -> RuntimeAssetService:
    return RuntimeAssetService(
        RuntimeAssetDeps(
            transaction=resources.database.transaction,
            store=SqlRuntimeAssetRepository,
            storage=resources.storage,
            screen=SafetyRuntimeAssetScreen(resources),
            url_ttl=timedelta(seconds=resources.settings.media.signed_url_ttl_seconds),
            limits=runtime_asset_limits(resources),
        )
    )


def runtime_asset_catalog_for(resources: Resources) -> RuntimeAssetCatalog:
    return RuntimeAssetCatalog(resources.database.transaction)


def runtime_asset_payloads_for(resources: Resources) -> RuntimeAssetPayloads:
    return RuntimeAssetPayloads(
        resources.database.transaction,
        resources.storage,
        max_total_bytes=resources.settings.render.max_runtime_asset_bytes,
    )


def runtime_asset_seeder_for(resources: Resources) -> RuntimeAssetSeeder:
    return RuntimeAssetSeeder(resources.database.transaction, resources.storage, limits=runtime_asset_limits(resources))


def get_runtime_asset_service(resources: ResourcesDep) -> RuntimeAssetService:
    return runtime_asset_service_for(resources)


RuntimeAssetServiceDep = Annotated[RuntimeAssetService, Depends(get_runtime_asset_service)]
