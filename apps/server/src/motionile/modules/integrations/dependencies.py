from typing import Annotated
from uuid import UUID

from fastapi import Depends

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import UnauthorizedError
from motionile.modules.access import IntegrationsManageDep
from motionile.modules.auth import CurrentPrincipalDep
from motionile.modules.integrations.admin_service import IntegrationsAdminService
from motionile.modules.integrations.factory import (
    authorization_server_for,
    integrations_admin_service_for,
    integrations_service_for,
)
from motionile.modules.integrations.oauth_server import AuthorizationServer
from motionile.modules.integrations.service import IntegrationsService


def get_integrations_service(resources: ResourcesDep) -> IntegrationsService:
    return integrations_service_for(resources)


def get_authorization_server(resources: ResourcesDep) -> AuthorizationServer:
    return authorization_server_for(resources)


def get_admin_service(resources: ResourcesDep) -> IntegrationsAdminService:
    return integrations_admin_service_for(resources)


def get_current_user_id(principal: CurrentPrincipalDep) -> UUID:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return principal.user_id


def get_admin_id(principal: IntegrationsManageDep) -> UUID:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return principal.user_id


IntegrationsServiceDep = Annotated[IntegrationsService, Depends(get_integrations_service)]
AuthorizationServerDep = Annotated[AuthorizationServer, Depends(get_authorization_server)]
IntegrationsAdminServiceDep = Annotated[IntegrationsAdminService, Depends(get_admin_service)]
IntegrationsUserIdDep = Annotated[UUID, Depends(get_current_user_id)]
IntegrationsAdminIdDep = Annotated[UUID, Depends(get_admin_id)]
