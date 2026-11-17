from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, status

import motionile.models  # noqa: F401 # type: ignore[reportUnusedImport]
from motionile.core.config import Settings, get_settings
from motionile.core.errors import problem_responses
from motionile.core.logging import configure_logging
from motionile.core.resources import Resources, build_resources
from motionile.core.tasks.app import create_task_app, open_for_deferring
from motionile.entrypoints.http_app import HttpAppSpec, Lifespan, build_http_app
from motionile.entrypoints.test_support import test_support_router
from motionile.mcp.confirmation_router import mcp_confirmations_router
from motionile.modules.access.router import access_admin_router
from motionile.modules.admin import admin_insights_router
from motionile.modules.auth import (
    AuthRuntime,
    MfaRequiredError,
    VerificationRequiredError,
    auth_router,
    identify_for_rate_limit,
    mfa_required_response,
    verification_required_response,
)
from motionile.modules.billing.admin_router import billing_admin_router
from motionile.modules.billing.router import billing_router
from motionile.modules.billing.webhook_router import webhook_router
from motionile.modules.brand import brand_admin_router, brand_fonts_router, brand_router
from motionile.modules.catalog.router import catalog_admin_router, catalog_router
from motionile.modules.credits.router import credits_router
from motionile.modules.generation import (
    admin_jobs_router,
    events_router,
    feedback_router,
    jobs_router,
    library_router,
    public_share_router,
    share_router,
    skills_try_router,
)
from motionile.modules.integrations import (
    integrations_admin_router,
    integrations_router,
    oauth_consent_router,
    oauth_discovery_router,
    oauth_router,
)
from motionile.modules.knowledge import knowledge_router
from motionile.modules.media import (
    media_router,
    media_usage_router,
    music_router,
    render_testbed_router,
    renders_router,
    scene_media_router,
    scene_upload_router,
    stock_router,
)
from motionile.modules.memory import memory_router
from motionile.modules.moderation import moderation_admin_router, reports_router
from motionile.modules.notifications.admin_router import suppressions_admin_router
from motionile.modules.notifications.webhook_router import ses_webhook_router
from motionile.modules.platform.router import platform_router
from motionile.modules.prompts import admin_prompts_router
from motionile.modules.publishing import (
    publications_router,
    publishing_admin_router,
    publishing_callbacks_router,
    publishing_captions_router,
    publishing_monitor_router,
    publishing_platforms_router,
    publishing_router,
)
from motionile.modules.runtime_assets import runtime_assets_admin_router
from motionile.modules.safety import safety_admin_router, safety_webhook_router
from motionile.modules.skills import (
    admin_skills_router,
    formats_router,
    skill_summaries_admin_router,
    skills_router,
    styles_router,
)
from motionile.modules.studio import studio_router
from motionile.modules.support import contact_router, support_admin_router
from motionile.modules.users.router import users_admin_router, users_router
from motionile.modules.voices import VoiceLookupImpl, voices_admin_router, voices_router

API_TITLE = "Motionile API"
APPLICATION_NAME = "motionile-api"


V1_ROUTERS: tuple[APIRouter, ...] = (
    auth_router,
    users_router,
    catalog_router,
    credits_router,
    billing_router,
    webhook_router,
    billing_admin_router,
    jobs_router,
    events_router,
    feedback_router,
    share_router,
    public_share_router,
    library_router,
    admin_jobs_router,
    media_router,
    renders_router,
    music_router,
    render_testbed_router,
    scene_media_router,
    stock_router,
    scene_upload_router,
    media_usage_router,
    voices_router,
    voices_admin_router,
    memory_router,
    studio_router,
    publishing_router,
    publishing_admin_router,
    publishing_callbacks_router,
    publishing_captions_router,
    publishing_monitor_router,
    publications_router,
    publishing_platforms_router,
    knowledge_router,
    access_admin_router,
    admin_insights_router,
    users_admin_router,
    platform_router,
    catalog_admin_router,
    admin_prompts_router,
    admin_skills_router,
    skill_summaries_admin_router,
    skills_router,
    skills_try_router,
    styles_router,
    formats_router,
    brand_router,
    brand_fonts_router,
    brand_admin_router,
    runtime_assets_admin_router,
    safety_admin_router,
    safety_webhook_router,
    reports_router,
    moderation_admin_router,
    contact_router,
    support_admin_router,
    ses_webhook_router,
    suppressions_admin_router,
    oauth_router,
    oauth_consent_router,
    integrations_router,
    integrations_admin_router,
    mcp_confirmations_router,
)


def build_v1_router(*, include_test_routes: bool) -> APIRouter:
    router = APIRouter(
        prefix="/v1",
        dependencies=[Depends(identify_for_rate_limit)],
        responses=problem_responses(
            status.HTTP_429_TOO_MANY_REQUESTS,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            status.HTTP_503_SERVICE_UNAVAILABLE,
        ),
    )
    for included in V1_ROUTERS:
        router.include_router(included)
    if include_test_routes:
        router.include_router(test_support_router)
    return router


def task_lifespan(settings: Settings) -> Lifespan:
    @asynccontextmanager
    async def open_tasks(_: FastAPI) -> AsyncGenerator[None]:
        async with open_for_deferring(create_task_app(settings), settings):
            yield

    return open_tasks


def create_app(
    settings: Settings | None = None,
    *,
    resources: Resources | None = None,
    include_test_routes: bool | None = None,
) -> FastAPI:
    resolved = settings or get_settings()
    configure_logging(resolved)
    with_test_routes = resolved.test_routes_enabled if include_test_routes is None else include_test_routes
    spec = HttpAppSpec(
        title=API_TITLE,
        routers=(
            build_v1_router(include_test_routes=with_test_routes and resolved.test_routes_enabled),
            oauth_discovery_router,
        ),
        lifespan_extra=task_lifespan(resolved),
    )
    app = build_http_app(
        spec,
        settings=resolved,
        resources=resources or build_resources(resolved, application_name=APPLICATION_NAME),
    )

    app.add_exception_handler(VerificationRequiredError, verification_required_response)
    app.add_exception_handler(MfaRequiredError, mfa_required_response)
    app.state.auth_runtime = AuthRuntime(app.state.resources)
    app.state.voice_lookup = VoiceLookupImpl()
    return app


app = create_app()
