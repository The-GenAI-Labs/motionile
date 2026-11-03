from typing import Annotated

from fastapi import Depends

from motionile.core.dependencies import ResourcesDep
from motionile.modules.publishing.admin_service import AdminPublishingService
from motionile.modules.publishing.platform_catalog import PlatformCatalog
from motionile.modules.publishing.publication_events import PublicationEvents
from motionile.modules.publishing.publication_factory import (
    admin_publishing_for,
    platform_catalog_for,
    publication_events_for,
    publications_service_for,
    publish_flow_for,
)
from motionile.modules.publishing.publication_service import PublicationsService
from motionile.modules.publishing.publish_flow import PublishFlow


def get_publications_service(resources: ResourcesDep) -> PublicationsService:
    return publications_service_for(resources)


def get_publish_flow(resources: ResourcesDep) -> PublishFlow:
    return publish_flow_for(resources)


def get_publication_events(resources: ResourcesDep) -> PublicationEvents:
    return publication_events_for(resources)


def get_platform_catalog(resources: ResourcesDep) -> PlatformCatalog:
    return platform_catalog_for(resources)


def get_admin_publishing(resources: ResourcesDep) -> AdminPublishingService:
    return admin_publishing_for(resources)


PublicationsServiceDep = Annotated[PublicationsService, Depends(get_publications_service)]
PublishFlowDep = Annotated[PublishFlow, Depends(get_publish_flow)]
PublicationEventsDep = Annotated[PublicationEvents, Depends(get_publication_events)]
PlatformCatalogDep = Annotated[PlatformCatalog, Depends(get_platform_catalog)]
AdminPublishingDep = Annotated[AdminPublishingService, Depends(get_admin_publishing)]
