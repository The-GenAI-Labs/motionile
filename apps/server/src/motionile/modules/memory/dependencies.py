from typing import Annotated
from uuid import UUID

from fastapi import Depends

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import UnauthorizedError
from motionile.core.resources import Resources
from motionile.modules.auth import CurrentPrincipalDep
from motionile.modules.memory.factory import build_memory_service
from motionile.modules.memory.service import MemoryService
from motionile.modules.memory.tasks import defer_embed, defer_propose_from_feedback


def memory_service_for(resources: Resources) -> MemoryService:
    return build_memory_service(resources, defer_embed, defer_propose_from_feedback)


def get_memory_service(resources: ResourcesDep) -> MemoryService:
    return memory_service_for(resources)


def get_current_user_id(principal: CurrentPrincipalDep) -> UUID:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return principal.user_id


MemoryServiceDep = Annotated[MemoryService, Depends(get_memory_service)]
CurrentUserIdDep = Annotated[UUID, Depends(get_current_user_id)]
