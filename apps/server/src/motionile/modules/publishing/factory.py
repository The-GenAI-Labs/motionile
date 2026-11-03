from datetime import timedelta

from motionile.core.http.safe_client import SafeHttpClient
from motionile.core.resources import Resources
from motionile.modules.publishing.account_limits import AccountLimitsService
from motionile.modules.publishing.domain import ConnectionKind, Platform
from motionile.modules.publishing.fake_controls import PublishingTestControls, SqlFlagEnabler
from motionile.modules.publishing.oauth import OAuthStateService, RedisStateStore, redirect_uri_for
from motionile.modules.publishing.providers import (
    ClientCredentials,
    ProviderConfig,
    ProviderDescriptor,
    ProviderHttp,
    ProviderRegistry,
    provider_registry,
)
from motionile.modules.publishing.providers.fake_remote import fake_registry
from motionile.modules.publishing.providers.fake_world import FakeWorld
from motionile.modules.publishing.repository import SqlPublishingRepository
from motionile.modules.publishing.runtime import PlatformFlagGate, PlatformPublishingRuntime
from motionile.modules.publishing.scopes import client_key_for
from motionile.modules.publishing.selection import SelectionStore
from motionile.modules.publishing.service import AccountsService
from motionile.modules.publishing.spec_service import SpecSeeder, SpecsService
from motionile.modules.publishing.vault import CredentialVault

PUBLISHING_READ_TIMEOUT_SECONDS = 60.0
GRAPH_PLATFORMS = frozenset({Platform.FACEBOOK, Platform.INSTAGRAM})


def vault_for(resources: Resources) -> CredentialVault:
    return CredentialVault(resources.key_ring)


def http_for(resources: Resources, descriptor: ProviderDescriptor) -> ProviderHttp:
    name = f"publishing.{descriptor.platform.value}"
    client = resources.provider_clients.get(name)
    if client is None:
        outbound = resources.settings.outbound_http
        client = SafeHttpClient(
            outbound.model_copy(
                update={"read_timeout_seconds": max(outbound.read_timeout_seconds, PUBLISHING_READ_TIMEOUT_SECONDS)}
            ),
            allowed_hosts=descriptor.allowed_hosts,
            insecure_test_origins=resources.settings.publishing.test_origins,
        )
        resources.provider_clients[name] = client
    return client


def config_for(resources: Resources, platform: Platform, variant: str) -> ProviderConfig | None:
    settings = resources.settings
    publishing = settings.publishing
    credentials = publishing.credentials_for(client_key_for(platform, variant))
    if credentials is None and platform.kind is ConnectionKind.OAUTH:
        return None
    audited = {
        Platform.YOUTUBE: publishing.youtube_api_audited,
        Platform.TIKTOK: publishing.tiktok_api_audited,
    }.get(platform, False)
    return ProviderConfig(
        platform=platform,
        client=ClientCredentials(credentials.client_id, credentials.client_secret) if credentials is not None else None,
        redirect_uri=redirect_uri_for(settings.publishing_redirect_base, platform),
        api_version=publishing.graph_api_version if platform in GRAPH_PLATFORMS else None,
        login_config_id=publishing.facebook_login_config_id if platform in GRAPH_PLATFORMS else None,
        audited=audited,
        pull_url_ttl=timedelta(seconds=publishing.pull_url_ttl_seconds),
    )


def fake_world_for(resources: Resources) -> FakeWorld:
    return FakeWorld(resources.redis_store)


def registry_for(resources: Resources) -> ProviderRegistry:
    if not resources.settings.publishing.fake_providers:
        return provider_registry
    return resources.shared_instance(
        "publishing.fake_registry",
        lambda: fake_registry(provider_registry, fake_world_for(resources), resources.clock),
    )


def publishing_test_controls_for(resources: Resources) -> PublishingTestControls:
    return PublishingTestControls(
        transaction=resources.database.transaction,
        store_factory=SqlPublishingRepository,
        vault=vault_for(resources),
        flags=SqlFlagEnabler(resources.redis_store),
        clock=resources.clock,
    )


def accounts_service_for(resources: Resources, registry: ProviderRegistry | None = None) -> AccountsService:
    vault = vault_for(resources)
    store = RedisStateStore(resources.redis_store)
    return AccountsService(
        transaction=resources.database.transaction,
        store_factory=SqlPublishingRepository,
        vault=vault,
        registry=registry if registry is not None else registry_for(resources),
        http_for=lambda descriptor: http_for(resources, descriptor),
        config_for=lambda platform, variant: config_for(resources, platform, variant),
        states=OAuthStateService(store, resources.redis_store.keys, resources.clock),
        selections=SelectionStore(store, resources.redis_store.keys, vault),
        gate=PlatformFlagGate(resources.redis_store),
        runtime=PlatformPublishingRuntime(resources.redis_store),
        publish_event=resources.events.publish_after_commit,
        clock=resources.clock,
        redirect_base=resources.settings.publishing_redirect_base,
    )


def account_limits_service_for(resources: Resources) -> AccountLimitsService:
    return AccountLimitsService(
        accounts_service_for(resources),
        RedisStateStore(resources.redis_store),
        resources.redis_store.keys,
        resources.clock,
    )


def specs_service_for(resources: Resources) -> SpecsService:
    return SpecsService(resources.database.transaction, SqlPublishingRepository)


def spec_seeder_for(resources: Resources) -> SpecSeeder:
    return SpecSeeder(resources.database.transaction, SqlPublishingRepository)
