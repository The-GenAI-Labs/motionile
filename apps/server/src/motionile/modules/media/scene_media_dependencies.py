from typing import Annotated

from fastapi import Depends

from motionile.core.dependencies import ResourcesDep
from motionile.modules.media.scene_media_service import (
    MediaUsageService,
    SceneMediaService,
    SceneUploadService,
    StockSearchService,
    media_usage_service_for,
    scene_media_service_for,
    scene_upload_service_for,
    stock_search_service_for,
)


def get_scene_media_service(resources: ResourcesDep) -> SceneMediaService:
    return scene_media_service_for(resources)


def get_stock_search_service(resources: ResourcesDep) -> StockSearchService:
    return stock_search_service_for(resources)


def get_scene_upload_service(resources: ResourcesDep) -> SceneUploadService:
    return scene_upload_service_for(resources)


def get_media_usage_service(resources: ResourcesDep) -> MediaUsageService:
    return media_usage_service_for(resources)


SceneMediaServiceDep = Annotated[SceneMediaService, Depends(get_scene_media_service)]
StockSearchServiceDep = Annotated[StockSearchService, Depends(get_stock_search_service)]
SceneUploadServiceDep = Annotated[SceneUploadService, Depends(get_scene_upload_service)]
MediaUsageServiceDep = Annotated[MediaUsageService, Depends(get_media_usage_service)]
