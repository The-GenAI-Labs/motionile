from typing import Annotated
from uuid import UUID

from fastapi import Depends

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import UnauthorizedError
from motionile.modules.auth import CurrentPrincipalDep
from motionile.modules.publishing.account_limits import AccountLimitsService
from motionile.modules.publishing.factory import account_limits_service_for, accounts_service_for, specs_service_for
from motionile.modules.publishing.service import AccountsService
from motionile.modules.publishing.spec_service import SpecsService


def get_accounts_service(resources: ResourcesDep) -> AccountsService:
    return accounts_service_for(resources)


def get_account_limits_service(resources: ResourcesDep) -> AccountLimitsService:
    return account_limits_service_for(resources)


def get_specs_service(resources: ResourcesDep) -> SpecsService:
    return specs_service_for(resources)


def get_current_user_id(principal: CurrentPrincipalDep) -> UUID:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return principal.user_id


AccountsServiceDep = Annotated[AccountsService, Depends(get_accounts_service)]
AccountLimitsServiceDep = Annotated[AccountLimitsService, Depends(get_account_limits_service)]
SpecsServiceDep = Annotated[SpecsService, Depends(get_specs_service)]
CurrentUserIdDep = Annotated[UUID, Depends(get_current_user_id)]
