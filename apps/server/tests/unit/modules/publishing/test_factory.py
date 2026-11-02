from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from pydantic import SecretStr
from tests.fakes.resources import make_resources
from tests.fakes.settings import make_settings

from motionile.core.config import AppEnv, AppSettings, AuthSettings, ProvidersMode, PublishingSettings, Settings
from motionile.core.http.safe_client import SafeHttpClient
from motionile.core.resources import Resources
from motionile.modules.publishing import OAUTH_SCOPES, Platform, accounts_service_for
from motionile.modules.publishing.factory import config_for, http_for
from motionile.modules.publishing.providers import ProviderRegistry
from motionile.modules.publishing.providers.fake import FakeScript, fake_descriptor, register_fake_provider
from motionile.modules.publishing.scopes import DEFAULT_VARIANT, PAGES_VARIANT, client_key_for, scopes_for


def settings_with(**publishing: object) -> Settings:
    return Settings(
        app=AppSettings(env=AppEnv.CI, providers_mode=ProvidersMode.FAKE),
        auth=AuthSettings(api_origin="https://api.motionile.test"),
        publishing=PublishingSettings.model_validate(publishing),
    )


@pytest.fixture
async def resources() -> AsyncIterator[Resources]:
    built = make_resources(
        settings_with(
            google_client_id="google-id",
            google_client_secret=SecretStr("google-secret"),
            facebook_app_id="fb-id",
            facebook_app_secret=SecretStr("fb-secret"),
            graph_api_version="v24.0",
            youtube_api_audited=True,
            pull_url_ttl_seconds=1_800,
            test_origins=("http://fake-platform:9000",),
        )
    )
    yield built
    await built.aclose()


def test_an_oauth_platform_without_a_client_has_no_config(resources: Resources) -> None:
    assert config_for(resources, Platform.X, DEFAULT_VARIANT) is None
    assert config_for(resources, Platform.LINKEDIN, DEFAULT_VARIANT) is None


def test_a_configured_platform_gets_its_client_redirect_audit_flag_and_url_lifetime(resources: Resources) -> None:
    youtube = config_for(resources, Platform.YOUTUBE, DEFAULT_VARIANT)
    blogger = config_for(resources, Platform.BLOGGER, DEFAULT_VARIANT)

    assert youtube is not None
    assert youtube.client is not None
    assert (youtube.client.client_id, youtube.client.client_secret.get_secret_value()) == ("google-id", "google-secret")
    assert youtube.redirect_uri == "https://api.motionile.test/v1/publishing/oauth/youtube/callback"
    assert youtube.audited is True
    assert youtube.api_version is None
    assert youtube.pull_url_ttl == timedelta(seconds=1_800)
    assert blogger is not None
    assert blogger.audited is False
    assert blogger.client == youtube.client


def test_meta_platforms_carry_the_graph_api_version(resources: Resources) -> None:
    facebook = config_for(resources, Platform.FACEBOOK, DEFAULT_VARIANT)

    assert facebook is not None
    assert facebook.api_version == "v24.0"


def test_api_key_platforms_need_no_client(resources: Resources) -> None:
    devto = config_for(resources, Platform.DEVTO, DEFAULT_VARIANT)

    assert devto is not None
    assert devto.client is None


def test_the_credentials_representation_never_shows_the_secret(resources: Resources) -> None:
    youtube = config_for(resources, Platform.YOUTUBE, DEFAULT_VARIANT)

    assert youtube is not None
    assert "google-secret" not in repr(youtube)


async def test_each_provider_gets_one_cached_client_limited_to_its_hosts(resources: Resources) -> None:
    descriptor = fake_descriptor(Platform.YOUTUBE)

    first = http_for(resources, descriptor)
    second = http_for(resources, descriptor)

    assert first is second
    assert isinstance(first, SafeHttpClient)
    assert first.allowed_hosts == frozenset(descriptor.allowed_hosts or ())
    assert resources.provider_clients["publishing.youtube"] is first
    assert first.insecure_test_origins == frozenset({"http://fake-platform:9000"})
    assert first.settings.read_timeout_seconds >= 60


async def test_the_service_is_built_from_the_resources(resources: Resources) -> None:
    registry = ProviderRegistry()
    register_fake_provider(registry, Platform.YOUTUBE, FakeScript())

    service = accounts_service_for(resources, registry)

    assert service is not accounts_service_for(resources, registry)


def test_the_scope_registry_covers_every_oauth_platform_with_a_default_variant() -> None:
    for platform, variants in OAUTH_SCOPES.items():
        assert variants[DEFAULT_VARIANT], platform
        assert all(scope == scope.strip() and scope for scopes in variants.values() for scope in scopes)
    assert set(OAUTH_SCOPES[Platform.LINKEDIN]) == {DEFAULT_VARIANT, PAGES_VARIANT}
    assert "https://www.googleapis.com/auth/blogger" not in scopes_for(Platform.YOUTUBE)
    assert not set(scopes_for(Platform.YOUTUBE)) & set(scopes_for(Platform.BLOGGER))


def test_the_client_key_separates_the_two_linkedin_apps() -> None:
    assert client_key_for(Platform.LINKEDIN, DEFAULT_VARIANT) == "linkedin"
    assert client_key_for(Platform.LINKEDIN, PAGES_VARIANT) == "linkedin_pages"
    assert client_key_for(Platform.YOUTUBE, DEFAULT_VARIANT) == "youtube"


def test_default_settings_leave_every_platform_unconfigured() -> None:
    resources = make_resources(make_settings())

    assert all(config_for(resources, platform, DEFAULT_VARIANT) is None for platform in OAUTH_SCOPES)
