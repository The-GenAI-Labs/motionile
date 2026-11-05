from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.mcp.errors import BearerRejectedError
from motionile.mcp.principal import McpPrincipal
from motionile.modules.integrations import IntegrationPrincipal, IntegrationsService, InvalidTokenError


def mcp_principal(principal: IntegrationPrincipal) -> McpPrincipal:
    return McpPrincipal(
        user_id=principal.user_id,
        scopes=frozenset(principal.scopes),
        grant_id=principal.grant_id,
        api_key_id=principal.api_key_id,
        client_id=principal.client_id,
        client_name=principal.client_name,
        daily_credit_limit=principal.daily_credit_limit,
    )


def integration_principal(principal: McpPrincipal) -> IntegrationPrincipal:
    return IntegrationPrincipal(
        user_id=principal.user_id,
        scopes=principal.scopes,
        grant_id=principal.grant_id,
        api_key_id=principal.api_key_id,
        client_id=principal.client_id,
        client_name=principal.client_name,
        daily_credit_limit=principal.daily_credit_limit,
    )


class IntegrationsGateway:
    def __init__(self, service: IntegrationsService) -> None:
        self._service = service

    async def authenticate(self, token: str) -> McpPrincipal:
        try:
            principal = await self._service.authenticate_bearer(token)
        except InvalidTokenError:
            raise BearerRejectedError from None
        return mcp_principal(principal)

    async def remaining(self, principal: McpPrincipal) -> int | None:
        return await self._service.remaining_daily_credits(integration_principal(principal))

    async def reserve(  # noqa: PLR0913
        self,
        session: AsyncSession,
        principal: McpPrincipal,
        *,
        tool: str,
        reference_type: str,
        reference_id: UUID,
        amount: int,
    ) -> None:
        await self._service.reserve_spend(
            session,
            integration_principal(principal),
            tool=tool,
            reference_type=reference_type,
            reference_id=reference_id,
            credits=amount,
        )
