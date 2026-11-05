from typing import Annotated, Final

from fastapi import Depends, Request

from motionile.core.bot.turnstile import require_turnstile
from motionile.core.dependencies import ResourcesDep
from motionile.core.resources import Resources
from motionile.modules.access import SupportReadDep
from motionile.modules.audit import context_from_request
from motionile.modules.auth import AuthRuntime, OAuthPrincipalDep, enforce_csrf
from motionile.modules.support.adapters import support_deps_for
from motionile.modules.support.service import ContactOrigin, ContactService, SupportAgent, SupportInbox

CONTACT_TURNSTILE_ACTION: Final = "contact"

verify_contact_turnstile = require_turnstile(CONTACT_TURNSTILE_ACTION)


def auth_runtime_of(request: Request) -> AuthRuntime:
    runtime: object = getattr(request.app.state, "auth_runtime", None)
    if not isinstance(runtime, AuthRuntime):
        raise TypeError("the auth runtime is not configured on the application")
    return runtime


async def protected_origin(request: Request, principal: OAuthPrincipalDep) -> ContactOrigin:
    await verify_contact_turnstile(request)
    client = request.client
    user_id = principal.user_id if principal is not None else None
    if user_id is not None:
        await enforce_csrf(request, auth_runtime_of(request))
    return ContactOrigin(
        user_id=user_id,
        ip=client.host if client is not None else None,
        user_agent=request.headers.get("user-agent"),
    )


def contact_service_for(resources: Resources) -> ContactService:
    return ContactService(support_deps_for(resources))


def support_inbox_for(resources: Resources) -> SupportInbox:
    return SupportInbox(support_deps_for(resources))


def get_contact_service(resources: ResourcesDep) -> ContactService:
    return contact_service_for(resources)


def get_support_inbox(resources: ResourcesDep) -> SupportInbox:
    return support_inbox_for(resources)


def current_agent(request: Request, principal: SupportReadDep) -> SupportAgent:
    return SupportAgent(user_id=principal.user_id, context=context_from_request(request))


SupportAgentDep = Annotated[SupportAgent, Depends(current_agent)]
ContactOriginDep = Annotated[ContactOrigin, Depends(protected_origin)]
ContactServiceDep = Annotated[ContactService, Depends(get_contact_service)]
SupportInboxDep = Annotated[SupportInbox, Depends(get_support_inbox)]
