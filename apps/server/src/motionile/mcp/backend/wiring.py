from typing import Final
from urllib.parse import urlsplit

from motionile.core.config import MediaDeliveryMode, Settings
from motionile.core.resources import Resources
from motionile.mcp.backend.account import AccountAdapter
from motionile.mcp.backend.brand import BrandAdapter
from motionile.mcp.backend.catalog import CatalogAdapter
from motionile.mcp.backend.creation import CreationAdapter
from motionile.mcp.backend.infra import (
    DatabaseAudit,
    EmfMetrics,
    IdempotencyReplays,
    RateLimitThrottle,
    RedisKeyValue,
)
from motionile.mcp.backend.integrations import IntegrationsGateway
from motionile.mcp.backend.knowledge import KnowledgeAdapter, MemoryAdapter
from motionile.mcp.backend.publishing import PublishingAdapter
from motionile.mcp.backend.safety import SafetyScreen
from motionile.mcp.backend.skills import SkillsAdapter
from motionile.mcp.backend.studio import StudioAdapter
from motionile.mcp.backend.videos import VideosAdapter
from motionile.mcp.context import Runtime
from motionile.mcp.links import WebLinks
from motionile.mcp.ports import Backends
from motionile.modules.integrations import integrations_service_for

RUNTIME_KEY: Final = "mcp.runtime"
GATEWAY_KEY: Final = "mcp.integrations"


def media_origin(settings: Settings) -> str | None:
    media = settings.media
    if media.delivery_mode is MediaDeliveryMode.CLOUDFRONT and media.cdn_domain:
        return f"https://{media.cdn_domain}"
    endpoint = settings.storage.public_endpoint_url or settings.storage.endpoint_url
    if endpoint is None:
        return None
    parts = urlsplit(endpoint)
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else None


def build_backends(resources: Resources, links: WebLinks) -> Backends:
    return Backends(
        catalog=CatalogAdapter(resources, links),
        skills=SkillsAdapter(resources),
        brand=BrandAdapter(resources, links),
        account=AccountAdapter(resources),
        videos=VideosAdapter(resources, links),
        creation=CreationAdapter(resources, links),
        knowledge=KnowledgeAdapter(resources),
        memory=MemoryAdapter(resources),
        publishing=PublishingAdapter(resources, links),
        studio=StudioAdapter(resources, links),
    )


def integrations_gateway_for(resources: Resources) -> IntegrationsGateway:
    return resources.shared_instance(GATEWAY_KEY, lambda: IntegrationsGateway(integrations_service_for(resources)))


def build_runtime(resources: Resources) -> Runtime:
    links = WebLinks(resources.settings.auth.web_origin)
    return Runtime(
        backends=build_backends(resources, links),
        spend=integrations_gateway_for(resources),
        throttle=RateLimitThrottle(resources.rate_limiter),
        screen=SafetyScreen(resources),
        audit=DatabaseAudit(resources.database),
        metrics=EmfMetrics(),
        replays=IdempotencyReplays(resources.idempotency),
        store=RedisKeyValue(resources.redis_store),
        links=links,
        clock=resources.clock,
    )


def runtime_for(resources: Resources) -> Runtime:
    return resources.shared_instance(RUNTIME_KEY, lambda: build_runtime(resources))
