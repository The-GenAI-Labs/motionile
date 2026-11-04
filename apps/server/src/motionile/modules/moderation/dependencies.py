from typing import Annotated, Final

from fastapi import Depends, Request

from motionile.core.bot.turnstile import require_turnstile
from motionile.core.dependencies import ResourcesDep
from motionile.core.resources import Resources
from motionile.modules.access import ModerationManageDep
from motionile.modules.audit import context_from_request
from motionile.modules.auth import AuthRuntime, OAuthPrincipalDep, enforce_csrf
from motionile.modules.moderation.adapters import moderation_deps_for
from motionile.modules.moderation.service import ModerationQueue, Moderator, Reporter, ReportIntake

REPORT_TURNSTILE_ACTION: Final = "report"

verify_report_turnstile = require_turnstile(REPORT_TURNSTILE_ACTION)


def auth_runtime_of(request: Request) -> AuthRuntime:
    runtime: object = getattr(request.app.state, "auth_runtime", None)
    if not isinstance(runtime, AuthRuntime):
        raise TypeError("the auth runtime is not configured on the application")
    return runtime


async def protected_reporter(request: Request, principal: OAuthPrincipalDep) -> Reporter:
    client = request.client
    ip = client.host if client is not None else None
    if principal is not None and principal.user_id is not None:
        await enforce_csrf(request, auth_runtime_of(request))
        return Reporter(user_id=principal.user_id, ip=ip)
    await verify_report_turnstile(request)
    return Reporter(user_id=None, ip=ip)


def report_intake_for(resources: Resources) -> ReportIntake:
    return ReportIntake(moderation_deps_for(resources))


def moderation_queue_for(resources: Resources) -> ModerationQueue:
    return ModerationQueue(moderation_deps_for(resources))


def get_report_intake(resources: ResourcesDep) -> ReportIntake:
    return report_intake_for(resources)


def get_moderation_queue(resources: ResourcesDep) -> ModerationQueue:
    return moderation_queue_for(resources)


def current_moderator(request: Request, principal: ModerationManageDep) -> Moderator:
    return Moderator(user_id=principal.user_id, context=context_from_request(request))


ReporterDep = Annotated[Reporter, Depends(protected_reporter)]
ReportIntakeDep = Annotated[ReportIntake, Depends(get_report_intake)]
ModerationQueueDep = Annotated[ModerationQueue, Depends(get_moderation_queue)]
ModeratorDep = Annotated[Moderator, Depends(current_moderator)]
