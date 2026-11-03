from collections.abc import AsyncIterator

import pytest
from tests.fakes.resources import make_resources
from tests.fakes.settings import make_settings

from motionile.core.config import AppEnv, ProvidersMode
from motionile.core.resources import Resources
from motionile.modules.publishing import Platform
from motionile.modules.publishing.factory import registry_for
from motionile.modules.publishing.providers import ProviderConfig, provider_registry
from motionile.modules.publishing.providers.fake import FAKE_HOSTS
from motionile.modules.publishing.providers.fake_remote import RemoteFakeProvider


async def resources_with(env: AppEnv, mode: ProvidersMode) -> Resources:
    return make_resources(make_settings(env, providers_mode=mode))


@pytest.fixture
async def fake_resources() -> AsyncIterator[Resources]:
    built = await resources_with(AppEnv.CI, ProvidersMode.FAKE)
    yield built
    await built.aclose()


@pytest.mark.parametrize("env", [AppEnv.CI, AppEnv.LOCAL])
async def test_fake_providers_in_local_and_ci_serve_the_fake_for_every_platform(env: AppEnv) -> None:
    resources = await resources_with(env, ProvidersMode.FAKE)

    registry = registry_for(resources)
    built = registry.build(ProviderConfig(platform=Platform.YOUTUBE), resources.http_client)
    await resources.aclose()

    assert registry is not provider_registry
    assert registry.platforms() == frozenset(Platform)
    assert registry.descriptor(Platform.YOUTUBE).allowed_hosts == FAKE_HOSTS
    assert isinstance(built, RemoteFakeProvider)


async def test_live_providers_keep_the_real_registry() -> None:
    resources = await resources_with(AppEnv.CI, ProvidersMode.LIVE)

    registry = registry_for(resources)
    await resources.aclose()

    assert registry is provider_registry


async def test_the_fake_registry_is_built_once_per_resources(fake_resources: Resources) -> None:
    assert registry_for(fake_resources) is registry_for(fake_resources)
