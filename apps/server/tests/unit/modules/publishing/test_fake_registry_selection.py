from collections.abc import AsyncIterator

import pytest
from tests.fakes.resources import make_resources

from motionile.core.config import AppEnv, AppSettings, ProvidersMode, PublishingSettings, Settings
from motionile.core.resources import Resources
from motionile.modules.publishing import Platform
from motionile.modules.publishing.factory import registry_for
from motionile.modules.publishing.providers import ProviderConfig, provider_registry
from motionile.modules.publishing.providers.fake import FAKE_HOSTS
from motionile.modules.publishing.providers.fake_remote import RemoteFakeProvider


def resources_with(env: AppEnv, mode: ProvidersMode, *, fake_providers: bool) -> Resources:
    return make_resources(
        Settings(
            app=AppSettings(env=env, providers_mode=mode),
            publishing=PublishingSettings(fake_providers=fake_providers),
        )
    )


@pytest.fixture
async def fake_resources() -> AsyncIterator[Resources]:
    built = resources_with(AppEnv.CI, ProvidersMode.FAKE, fake_providers=True)
    yield built
    await built.aclose()


@pytest.mark.parametrize("env", [AppEnv.CI, AppEnv.LOCAL])
async def test_enabling_fake_publishing_providers_serves_the_fake_for_every_platform(env: AppEnv) -> None:
    resources = resources_with(env, ProvidersMode.FAKE, fake_providers=True)

    registry = registry_for(resources)
    built = registry.build(ProviderConfig(platform=Platform.YOUTUBE), resources.http_client)
    await resources.aclose()

    assert registry is not provider_registry
    assert registry.platforms() == frozenset(Platform)
    assert registry.descriptor(Platform.YOUTUBE).allowed_hosts == FAKE_HOSTS
    assert isinstance(built, RemoteFakeProvider)


@pytest.mark.parametrize(("env", "mode"), [(AppEnv.CI, ProvidersMode.FAKE), (AppEnv.CI, ProvidersMode.LIVE)])
async def test_without_the_setting_the_real_registry_is_served_even_with_fake_providers(
    env: AppEnv, mode: ProvidersMode
) -> None:
    resources = resources_with(env, mode, fake_providers=False)

    registry = registry_for(resources)
    await resources.aclose()

    assert registry is provider_registry


async def test_the_fake_registry_is_built_once_per_resources(fake_resources: Resources) -> None:
    assert registry_for(fake_resources) is registry_for(fake_resources)
