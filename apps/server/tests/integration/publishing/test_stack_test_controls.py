from tests.integration.publishing.support import PublishingRig

from motionile.entrypoints.test_support_publishing import seed_completed_job
from motionile.modules.generation import generation_service_for
from motionile.modules.media import Aspect, media_service_for
from motionile.modules.publishing import (
    FakeWorld,
    Platform,
    PostState,
    SeededAccount,
    SpecOverrides,
    Stage,
    StatusScript,
    accounts_service_for,
    publishing_test_controls_for,
)
from motionile.modules.publishing.domain import GLOBAL_PUBLISHING_FLAG
from motionile.modules.publishing.job_catalog import GenerationJobCatalog
from motionile.modules.publishing.providers import StatusQuery, provider_registry
from motionile.modules.publishing.providers.fake_remote import fake_registry
from motionile.modules.publishing.repository import SqlPublishingRepository
from motionile.modules.publishing.runtime import PlatformFlagGate


async def test_the_seeded_job_is_a_completed_publishable_job_with_a_stored_file_per_aspect(
    rig: PublishingRig,
) -> None:
    resources = rig.resources
    aspects = [Aspect.LANDSCAPE, Aspect.PORTRAIT]

    seeded = await seed_completed_job(resources, rig.owner, aspects, 20)

    catalog = GenerationJobCatalog(generation_service_for(resources))
    async with resources.database.transaction() as session:
        job = await catalog.publishable(session, rig.owner, seeded.job_id)
        files = await media_service_for(resources).rendition_files(session, rig.owner, job.render_id)
    assert job.render_id == seeded.render_id
    assert job.aspects == tuple(aspects)
    assert {item.aspect for item in files} == set(aspects)
    for item in files:
        assert await resources.storage.exists(item.storage_key)
        assert item.poster_key is not None
        assert await resources.storage.exists(item.poster_key)


async def test_enabling_platforms_makes_them_available_through_the_flag_gate_with_the_chosen_limits(
    rig: PublishingRig,
) -> None:
    resources = rig.resources
    controls = publishing_test_controls_for(resources)

    enabled = await controls.enable_platforms(rig.owner, [Platform.X, Platform.YOUTUBE], SpecOverrides(7, 70, 3))

    assert enabled == [Platform.X, Platform.YOUTUBE]
    gate = PlatformFlagGate(resources.redis_store)
    async with resources.database.transaction() as session:
        spec = await SqlPublishingRepository(session).get_spec("x")
        assert spec is not None
        assert (spec.is_enabled, spec.rate_limit_per_hour, spec.rate_limit_per_day, spec.account_limit_per_day) == (
            True,
            7,
            70,
            3,
        )
        for key in (GLOBAL_PUBLISHING_FLAG, Platform.X.flag_key, Platform.YOUTUBE.flag_key):
            assert await gate.is_enabled(session, rig.owner, key) is True
        assert await gate.is_enabled(session, rig.owner, Platform.TIKTOK.flag_key) is False


async def test_a_seeded_account_opens_with_the_vault_and_disconnecting_it_deletes_the_credentials(
    rig: PublishingRig,
) -> None:
    resources = rig.resources
    controls = publishing_test_controls_for(resources)
    registry = fake_registry(provider_registry, FakeWorld(resources.redis_store), resources.clock)
    service = accounts_service_for(resources, registry)
    await controls.enable_platforms(rig.owner, [Platform.YOUTUBE])

    created = await controls.seed_account(rig.owner, SeededAccount(Platform.YOUTUBE, "chan-1", "@seeded"))
    loaded = await service.runtime_context(rig.owner, created.id)

    assert loaded.context.tokens.access_token.get_secret_value() == created.credential_markers[0]
    assert await controls.credentials_stored(rig.owner, created.id) is True

    await service.disconnect_account(rig.owner, created.id)

    assert await controls.credentials_stored(rig.owner, created.id) is False
    world = FakeWorld(resources.redis_store)
    assert [call.stage for call in await world.calls(Platform.YOUTUBE, created.id)] == [Stage.REVOKE]


async def test_a_scripted_status_reaches_the_provider_the_service_builds(rig: PublishingRig) -> None:
    resources = rig.resources
    world = FakeWorld(resources.redis_store)
    controls = publishing_test_controls_for(resources)
    registry = fake_registry(provider_registry, world, resources.clock)
    service = accounts_service_for(resources, registry)
    await controls.enable_platforms(rig.owner, [Platform.LINKEDIN])
    created = await controls.seed_account(rig.owner, SeededAccount(Platform.LINKEDIN, "member-1"))
    await world.put_status(
        Platform.LINKEDIN,
        created.id,
        StatusScript(state=PostState.PUBLISHED, external_post_id="urn:post:1", external_url="https://example.com/p/1"),
    )

    loaded = await service.runtime_context(rig.owner, created.id)
    provider = service.provider_of(loaded)
    now = resources.clock.now()

    found = await provider.fetch_status(loaded.context, StatusQuery(window_start=now, window_end=now))

    assert (found.state, found.external_url) == (PostState.PUBLISHED, "https://example.com/p/1")
