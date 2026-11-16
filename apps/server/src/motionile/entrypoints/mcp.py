from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import cast

from fastapi import FastAPI
from mcp.server.transport_security import TransportSecuritySettings

import motionile.models  # noqa: F401 # type: ignore[reportUnusedImport]
from motionile import __version__
from motionile.core.config import Settings, get_settings
from motionile.core.errors import register_exception_handlers
from motionile.core.health import health_router
from motionile.core.logging import configure_logging
from motionile.core.middleware.access_log import AccessLogMiddleware
from motionile.core.middleware.request_id import RequestIdMiddleware
from motionile.core.middleware.security_headers import SecurityHeadersMiddleware
from motionile.core.middleware.unhandled_errors import UnhandledErrorMiddleware
from motionile.core.observability import configure_observability
from motionile.core.resources import Resources, build_resources
from motionile.core.tasks.app import create_task_app, open_for_deferring
from motionile.entrypoints.http_app import resources_lifespan
from motionile.mcp import McpApplication, McpAuthMiddleware, ProtectedResource, protected_resource_router
from motionile.mcp.backend.listen_slots import listen_slots_for
from motionile.mcp.backend.wiring import integrations_gateway_for, media_origin, runtime_for
from motionile.mcp.resource_catalog import ResourceCatalog
from motionile.mcp.subscriptions import PubSub, PubSubClient, RedisSubscriptionBus
from motionile.mcp.tools import tool_registry

MCP_TITLE = "Motionile MCP"
APPLICATION_NAME = "motionile-mcp"
SERVICE_NAME = "mcp"


def redis_pubsub(resources: Resources) -> Callable[[], PubSub]:
    def open_pubsub() -> PubSub:
        return cast("PubSubClient", resources.redis).pubsub()

    return open_pubsub


def protected_resource(settings: Settings) -> ProtectedResource:
    return ProtectedResource(
        resource_url=settings.mcp.resource_url,
        issuer=settings.oauth_issuer,
        documentation_url=f"{settings.auth.web_origin}/integrations/mcp",
    )


def transport_security(settings: Settings) -> TransportSecuritySettings:
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(settings.mcp.transport_hosts),
        allowed_origins=list(settings.mcp.allowed_origins),
    )


def create_app(settings: Settings | None = None, *, resources: Resources | None = None) -> FastAPI:
    resolved = settings or get_settings()
    configure_logging(resolved)
    configure_observability(resolved)
    built = resources or build_resources(resolved, application_name=APPLICATION_NAME)
    runtime = runtime_for(built)
    bus = RedisSubscriptionBus(redis_pubsub(built), resolved.redis.key_prefix, runtime.backends.videos)
    server = McpApplication(
        registry=tool_registry(),
        runtime=runtime,
        resources=ResourceCatalog(runtime, media_origin(resolved)),
        bus=bus,
        request_state_keys=[key.get_secret_value() for key in resolved.mcp.request_state_keys],
        listen_slots=listen_slots_for(built),
    ).build()
    resource = protected_resource(resolved)
    sdk_app = server.streamable_http_app(
        streamable_http_path=resource.endpoint_path,
        stateless_http=True,
        transport_security=transport_security(resolved),
        max_request_body_size=resolved.mcp.max_request_bytes,
    )

    @asynccontextmanager
    async def serve(_: FastAPI) -> AsyncGenerator[None]:
        async with (
            open_for_deferring(create_task_app(resolved), resolved),
            server.session_manager.run(),
            bus.running(),
        ):
            yield

    app = FastAPI(
        title=MCP_TITLE,
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=resources_lifespan(serve),
    )
    app.state.resources = built
    register_exception_handlers(app)
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(
        SecurityHeadersMiddleware,
        hsts_max_age_seconds=0 if resolved.is_local else resolved.security.hsts_max_age_seconds,
    )
    app.add_middleware(AccessLogMiddleware, enabled=resolved.logging.access_log, service=SERVICE_NAME)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health_router)
    app.include_router(protected_resource_router(resource))
    app.mount(
        "/",
        McpAuthMiddleware(
            sdk_app,
            authenticator=integrations_gateway_for(built),
            resource=resource,
            max_body_bytes=resolved.mcp.max_request_bytes,
        ),
    )
    return app


app = create_app()
