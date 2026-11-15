from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.dependencies import DatabaseDep, PrincipalDep, RedisStoreDep
from motionile.core.errors import UnauthorizedError, request_id_of
from motionile.core.redis import RedisStore
from motionile.core.security.denials import AuthorizationDenial, DenialReason, log_authorization_denied, route_of
from motionile.core.security.rbac import MfaEnrollmentRequiredError, PermissionDeniedError, Principal, PrincipalKind
from motionile.modules.access.service import (
    SUPER_ADMIN,
    EffectiveAccess,
    admin_mfa_required,
    admin_permission_keys,
    resolve_access,
)


class RequirePermission:
    def __init__(self, permission: str) -> None:
        self.permission = permission

    async def __call__(
        self, request: Request, principal: PrincipalDep, database: DatabaseDep, redis: RedisStoreDep
    ) -> Principal:
        if principal is None or principal.user_id is None:
            self.log_denied(request, principal, "unauthenticated")
            raise UnauthorizedError(code="unauthenticated")
        async with database.transaction() as session:
            access = await resolve_access(session, redis, principal.user_id)
            granted = SUPER_ADMIN in access.roles or self.permission in access.permissions
            needs_mfa = granted and await self.needs_mfa(session, redis, principal)
        if not granted:
            self.log_denied(request, principal, "permission_denied")
            raise PermissionDeniedError(f"Missing permission {self.permission}.")
        if needs_mfa:
            self.log_denied(request, principal, "mfa_enrollment_required")
            raise MfaEnrollmentRequiredError
        return self.authorized(principal, access)

    def log_denied(self, request: Request, principal: Principal | None, reason: DenialReason) -> None:
        log_authorization_denied(
            AuthorizationDenial(
                reason=reason,
                route=route_of(request),
                principal_kind=principal.kind.value if principal is not None else "anonymous",
                user_id=principal.user_id if principal is not None else None,
                permission=self.permission,
                request_id=request_id_of(request),
            )
        )

    async def needs_mfa(self, session: AsyncSession, redis: RedisStore, principal: Principal) -> bool:
        if principal.kind is not PrincipalKind.USER or principal.mfa:
            return False
        if self.permission not in await admin_permission_keys(session, redis):
            return False
        return await admin_mfa_required(session, redis)

    def authorized(self, principal: Principal, access: EffectiveAccess) -> Principal:
        return Principal(
            kind=principal.kind,
            user_id=principal.user_id,
            roles=access.roles,
            permissions=access.permissions,
            session_id=principal.session_id,
            api_key_id=principal.api_key_id,
            mfa=principal.mfa,
        )


UsersReadDep = Annotated[Principal, Depends(RequirePermission("users.read"))]
UsersManageDep = Annotated[Principal, Depends(RequirePermission("users.manage"))]
UsersRolesAssignDep = Annotated[Principal, Depends(RequirePermission("users.roles.assign"))]
RolesReadDep = Annotated[Principal, Depends(RequirePermission("roles.read"))]
RolesManageDep = Annotated[Principal, Depends(RequirePermission("roles.manage"))]
AuditReadDep = Annotated[Principal, Depends(RequirePermission("audit.read"))]
AnalyticsReadDep = Annotated[Principal, Depends(RequirePermission("analytics.read"))]
SettingsReadDep = Annotated[Principal, Depends(RequirePermission("settings.read"))]
SettingsManageDep = Annotated[Principal, Depends(RequirePermission("settings.manage"))]
FlagsManageDep = Annotated[Principal, Depends(RequirePermission("flags.manage"))]
CatalogManageDep = Annotated[Principal, Depends(RequirePermission("catalog.manage"))]
BillingReadDep = Annotated[Principal, Depends(RequirePermission("billing.read"))]
BillingProductsManageDep = Annotated[Principal, Depends(RequirePermission("billing.products.manage"))]
BillingRefundsCreateDep = Annotated[Principal, Depends(RequirePermission("billing.refunds.create"))]
BillingCreditsAdjustDep = Annotated[Principal, Depends(RequirePermission("billing.credits.adjust"))]
BillingWebhooksManageDep = Annotated[Principal, Depends(RequirePermission("billing.webhooks.manage"))]
RenderTestbedDep = Annotated[Principal, Depends(RequirePermission("render.testbed"))]
VoicesManageDep = Annotated[Principal, Depends(RequirePermission("voices.manage"))]
MusicManageDep = Annotated[Principal, Depends(RequirePermission("music.manage"))]
PromptsManageDep = Annotated[Principal, Depends(RequirePermission("prompts.manage"))]
EvalsRunDep = Annotated[Principal, Depends(RequirePermission("evals.run"))]
SkillsManageDep = Annotated[Principal, Depends(RequirePermission("skills.manage"))]
PublishingReadAllDep = Annotated[Principal, Depends(RequirePermission("publishing.read_all"))]
PublishingSpecsManageDep = Annotated[Principal, Depends(RequirePermission("publishing.specs.manage"))]
ModerationManageDep = Annotated[Principal, Depends(RequirePermission("moderation.manage"))]
SupportReadDep = Annotated[Principal, Depends(RequirePermission("support.read"))]
IntegrationsManageDep = Annotated[Principal, Depends(RequirePermission("integrations.manage"))]
SafetyReviewDep = Annotated[Principal, Depends(RequirePermission("safety.review"))]
SafetySettingsDep = Annotated[Principal, Depends(RequirePermission("safety.settings"))]
BrandFontsManageDep = Annotated[Principal, Depends(RequirePermission("brand.fonts.manage"))]
RuntimeAssetsManageDep = Annotated[Principal, Depends(RequirePermission("runtime.assets.manage"))]
