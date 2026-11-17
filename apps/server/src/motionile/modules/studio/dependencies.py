from typing import Annotated
from uuid import UUID

from fastapi import Depends

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import UnauthorizedError
from motionile.modules.auth import CurrentPrincipalDep
from motionile.modules.media import StreamSlots
from motionile.modules.studio.agent_service import StudioAgentService
from motionile.modules.studio.asset_service import StudioAssetService
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.export_service import StudioExportService
from motionile.modules.studio.factory import (
    studio_agent_service_for,
    studio_asset_service_for,
    studio_events_for,
    studio_export_service_for,
    studio_service_for,
    studio_stream_slots_for,
)
from motionile.modules.studio.service import StudioService


def get_current_user_id(principal: CurrentPrincipalDep) -> UUID:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return principal.user_id


def get_studio_service(resources: ResourcesDep) -> StudioService:
    return studio_service_for(resources)


def get_asset_service(resources: ResourcesDep) -> StudioAssetService:
    return studio_asset_service_for(resources)


def get_export_service(resources: ResourcesDep) -> StudioExportService:
    return studio_export_service_for(resources)


def get_agent_service(resources: ResourcesDep) -> StudioAgentService:
    return studio_agent_service_for(resources)


def get_events(resources: ResourcesDep) -> StudioEvents:
    return studio_events_for(resources)


def get_stream_slots(resources: ResourcesDep) -> StreamSlots:
    return studio_stream_slots_for(resources)


CurrentUserIdDep = Annotated[UUID, Depends(get_current_user_id)]
StudioServiceDep = Annotated[StudioService, Depends(get_studio_service)]
StudioAssetServiceDep = Annotated[StudioAssetService, Depends(get_asset_service)]
StudioExportServiceDep = Annotated[StudioExportService, Depends(get_export_service)]
StudioAgentServiceDep = Annotated[StudioAgentService, Depends(get_agent_service)]
StudioEventsDep = Annotated[StudioEvents, Depends(get_events)]
StudioStreamSlotsDep = Annotated[StreamSlots, Depends(get_stream_slots)]
