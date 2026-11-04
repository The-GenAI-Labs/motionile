from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import pytest
from pydantic import SecretStr
from tests.fakes.resources import make_resources

from motionile.core.config import AppEnv, AppSettings, AuthSettings, ProvidersMode, PublishingSettings, Settings
from motionile.core.resources import Resources
from motionile.modules.media import Aspect
from motionile.modules.publishing import Platform, load_spec_directory
from motionile.modules.publishing.factory import config_for
from motionile.modules.publishing.providers import provider_registry
from motionile.modules.publishing.providers.facebook import FacebookProvider
from motionile.modules.publishing.providers.instagram import InstagramProvider
from motionile.modules.publishing.providers.threads import ThreadsProvider
from motionile.modules.publishing.scopes import DEFAULT_VARIANT, client_key_for, scopes_for

SEEDS = Path(__file__).resolve().parents[4] / "seeds" / "platform_specs"
META_PLATFORMS = (Platform.FACEBOOK, Platform.INSTAGRAM, Platform.THREADS)
VERIFIED = date(2026, 11, 2)


@pytest.fixture
async def resources() -> AsyncIterator[Resources]:
    built = make_resources(
        Settings(
            app=AppSettings(env=AppEnv.CI, providers_mode=ProvidersMode.FAKE),
            auth=AuthSettings(api_origin="https://api.motionile.test"),
            publishing=PublishingSettings(
                facebook_app_id="meta-app",
                facebook_app_secret=SecretStr("meta-secret"),
                facebook_login_config_id="config-1",
                threads_app_id="threads-app",
                threads_app_secret=SecretStr("threads-secret"),
            ),
        )
    )
    yield built
    await built.aclose()


@pytest.mark.parametrize("platform", META_PLATFORMS)
def test_every_meta_seed_cites_official_sources_and_the_verification_date(platform: Platform) -> None:
    seed = next(item for item in load_spec_directory(SEEDS) if item.platform is platform)

    assert seed.metadata.verified_on == VERIFIED
    assert all(url.startswith("https://developers.facebook.com/") for url in seed.metadata.source_urls)
    assert seed.metadata.notes
    assert seed.aspects == [Aspect.PORTRAIT]
    assert seed.revision >= 1


def test_the_verified_limits_are_seeded_per_platform() -> None:
    seeds = {seed.platform: seed for seed in load_spec_directory(SEEDS)}

    facebook, instagram, threads = seeds[Platform.FACEBOOK], seeds[Platform.INSTAGRAM], seeds[Platform.THREADS]
    assert (facebook.min_duration_ms, facebook.max_duration_ms, facebook.account_limit_per_day) == (3_000, 90_000, 30)
    assert (instagram.min_duration_ms, instagram.max_duration_ms) == (3_000, 900_000)
    assert (instagram.caption_max_chars, instagram.hashtag_max, instagram.account_limit_per_day) == (2_200, 30, 50)
    assert (threads.max_duration_ms, threads.max_size_bytes, threads.caption_max_chars) == (300_000, 1_000_000_000, 500)
    assert (threads.hashtag_max, threads.account_limit_per_day) == (1, 250)
    assert (facebook.api_version, instagram.api_version, threads.api_version) == ("v26.0", "v26.0", "v1.0")


def test_the_providers_register_themselves_with_their_descriptors() -> None:
    assert provider_registry.descriptor(Platform.FACEBOOK) is FacebookProvider.descriptor
    assert provider_registry.descriptor(Platform.INSTAGRAM) is InstagramProvider.descriptor
    assert provider_registry.descriptor(Platform.THREADS) is ThreadsProvider.descriptor


def test_instagram_is_built_on_facebook_login_with_the_shared_meta_app(resources: Resources) -> None:
    instagram = config_for(resources, Platform.INSTAGRAM, DEFAULT_VARIANT)
    facebook = config_for(resources, Platform.FACEBOOK, DEFAULT_VARIANT)

    assert client_key_for(Platform.INSTAGRAM) == "facebook"
    assert instagram is not None
    assert facebook is not None
    assert instagram.client == facebook.client
    assert instagram.client is not None
    assert instagram.client.client_id == "meta-app"
    assert instagram.api_version == facebook.api_version == "v26.0"
    assert instagram.login_config_id == facebook.login_config_id == "config-1"
    assert instagram.redirect_uri == "https://api.motionile.test/v1/publishing/oauth/instagram/callback"
    assert set(scopes_for(Platform.INSTAGRAM)) == {
        "instagram_basic",
        "instagram_content_publish",
        "pages_show_list",
        "pages_read_engagement",
    }
    assert not any(scope.startswith("instagram_business") for scope in scopes_for(Platform.INSTAGRAM))


def test_threads_uses_its_own_app_and_its_own_api_version(resources: Resources) -> None:
    threads = config_for(resources, Platform.THREADS, DEFAULT_VARIANT)

    assert threads is not None
    assert threads.client is not None
    assert threads.client.client_id == "threads-app"
    assert threads.api_version is None
    assert threads.login_config_id is None
    assert scopes_for(Platform.THREADS) == ("threads_basic", "threads_content_publish")
