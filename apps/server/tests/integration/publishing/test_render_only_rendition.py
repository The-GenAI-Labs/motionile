from collections.abc import AsyncIterator

import pytest
from tests.integration.publishing.conftest import started_rig
from tests.integration.publishing.support import FUNDS, JOB_TITLE, PLATFORM_PRICE, PublishingRig, purge_publishing_data
from tests.integration.publishing.support_media import COMPOSITION, VIDEO_BYTES, RealMedia, build_real_media

from motionile.core.resources import Resources
from motionile.core.storage.s3 import S3Storage
from motionile.modules.media import Aspect
from motionile.modules.publishing.domain import Platform, PublicationStatus, TargetStatus
from motionile.modules.publishing.exceptions import PublicationTargetsInvalidError
from motionile.modules.publishing.ports import PublishableJob

EXTRA = 5
TOTAL = PLATFORM_PRICE + EXTRA


@pytest.fixture
async def real_rig(resources: Resources) -> AsyncIterator[tuple[PublishingRig, RealMedia]]:
    storage = resources.storage
    assert isinstance(storage, S3Storage)
    await storage.ensure_bucket()
    real = build_real_media(resources)
    rig, snapshot = await started_rig(resources, real.gateway)
    aspects = [Aspect.LANDSCAPE, Aspect.PORTRAIT]
    source = await real.create_source_render(rig.owner, aspects)
    real.dispatched.ids.clear()
    rig.job = PublishableJob(rig.job.id, source, JOB_TITLE, 5_000, tuple(aspects))
    rig.jobs.add(rig.owner, rig.job)
    yield rig, real
    await purge_publishing_data(resources.database, [rig.owner])
    await snapshot.restore(resources.database)


async def test_the_estimate_adds_the_render_only_cost_for_an_aspect_the_job_does_not_have(
    real_rig: tuple[PublishingRig, RealMedia],
) -> None:
    rig, _ = real_rig
    x_account = await rig.connect(Platform.X)
    youtube = await rig.connect(Platform.YOUTUBE)
    publication_id = await rig.create(
        [
            rig.target(Platform.X, x_account, aspect=Aspect.SQUARE),
            rig.target(Platform.YOUTUBE, youtube, aspect=Aspect.LANDSCAPE),
        ]
    )

    estimate = await rig.service.estimate(rig.owner, publication_id)

    by_platform = {item.platform: item for item in estimate.targets}
    assert by_platform[Platform.X].needs_render is True
    assert (by_platform[Platform.X].platform_credits, by_platform[Platform.X].rendition_credits) == (
        PLATFORM_PRICE,
        EXTRA,
    )
    assert by_platform[Platform.YOUTUBE].needs_render is False
    assert by_platform[Platform.YOUTUBE].rendition_credits == 0
    assert estimate.total_credits == TOTAL + PLATFORM_PRICE


async def test_a_missing_aspect_is_rendered_alone_from_the_jobs_composition_and_narration(
    real_rig: tuple[PublishingRig, RealMedia],
) -> None:
    rig, real = real_rig
    account = await rig.connect(Platform.X)
    publication_id = await rig.publish([rig.target(Platform.X, account, aspect=Aspect.SQUARE)])
    contacted = len(rig.world.x.requests)

    await rig.pump()

    target = await rig.only_target(publication_id)
    renders = await rig.rows(
        "SELECT id, source, status, options, composition_asset_id FROM renders WHERE owner_user_id = :owner "
        "AND options <> '{}'::jsonb ORDER BY created_at, id",
        owner=rig.owner,
    )
    source, variant = renders
    assert target.status is TargetStatus.PENDING
    assert [row["id"] for row in renders[1:]] == real.dispatched.ids
    assert variant["source"] == "job"
    assert variant["status"] == "queued"
    assert variant["options"]["aspects"] == ["1:1"]
    assert source["options"]["aspects"] == ["16:9", "9:16"]
    assert variant["options"]["narration"] == source["options"]["narration"]
    assert variant["options"]["fps"] == source["options"]["fps"]
    state = await rig.scalar(
        "SELECT state -> 'render' ->> 'renderId' FROM publication_targets WHERE id = :id", id=target.id
    )
    assert state == str(variant["id"])
    keys = await rig.rows("SELECT storage_key FROM assets WHERE id = :id", id=variant["composition_asset_id"])
    assert b"".join([chunk async for chunk in real.storage.get(keys[0]["storage_key"])]) == COMPOSITION.encode()
    assert len(rig.world.x.requests) == contacted
    assert [item.delay.total_seconds() for item in rig.dispatch.queue if item.delay] == [10.0]
    assert await rig.wallet() == (FUNDS, TOTAL)


async def test_the_target_publishes_the_new_rendition_when_the_render_finishes_and_pays_for_it(
    real_rig: tuple[PublishingRig, RealMedia],
) -> None:
    rig, real = real_rig
    account = await rig.connect(Platform.X)
    publication_id = await rig.publish([rig.target(Platform.X, account, aspect=Aspect.SQUARE)])
    await rig.pump()
    variant = real.dispatched.ids[0]
    await real.finish_render(rig.owner, variant, [Aspect.SQUARE])

    await rig.pump(advance=True)

    done = await rig.only_target(publication_id)
    upload = next(iter(rig.world.x.uploads.values()))
    assert done.status is TargetStatus.PUBLISHED
    assert done.rendition_id is not None
    assert b"".join(upload.segments[index] for index in sorted(upload.segments)) == VIDEO_BYTES
    assert (done.credits_reserved, done.credits_charged) == (TOTAL, TOTAL)
    assert await rig.wallet() == (FUNDS - TOTAL, 0)
    assert (await rig.view(publication_id)).status is PublicationStatus.COMPLETED


async def test_targets_of_the_same_job_and_aspect_share_one_render_only_rendition(
    real_rig: tuple[PublishingRig, RealMedia],
) -> None:
    rig, real = real_rig
    x_account = await rig.connect(Platform.X)
    youtube = await rig.connect(Platform.YOUTUBE)
    publication_id = await rig.publish(
        [
            rig.target(Platform.X, x_account, aspect=Aspect.SQUARE),
            rig.target(Platform.YOUTUBE, youtube, aspect=Aspect.SQUARE),
        ]
    )
    await rig.pump()
    assert len(real.dispatched.ids) == 1
    await real.finish_render(rig.owner, real.dispatched.ids[0], [Aspect.SQUARE])

    await rig.pump(advance=True)

    view = await rig.view(publication_id)
    paid = sorted(target.credits_charged for target in view.targets)
    assert [target.status for target in view.targets] == [TargetStatus.PUBLISHED, TargetStatus.PUBLISHED]
    assert len(real.dispatched.ids) == 1
    assert paid == [PLATFORM_PRICE, TOTAL]
    assert await rig.wallet() == (FUNDS - TOTAL - PLATFORM_PRICE, 0)


async def test_a_render_that_fails_fails_the_target_and_returns_every_credit(
    real_rig: tuple[PublishingRig, RealMedia],
) -> None:
    rig, real = real_rig
    account = await rig.connect(Platform.X)
    publication_id = await rig.publish([rig.target(Platform.X, account, aspect=Aspect.SQUARE)])
    await rig.pump()
    await real.fail_render(real.dispatched.ids[0])

    await rig.pump(advance=True)

    target = await rig.only_target(publication_id)
    assert target.status is TargetStatus.FAILED
    assert target.last_error_code == "rendition_failed"
    assert len(rig.world.x.tweets) == 0
    assert await rig.wallet() == (FUNDS, 0)
    assert await rig.reservation_statuses(publication_id) == ["released"]


async def test_an_aspect_the_platform_does_not_accept_is_never_rendered(
    real_rig: tuple[PublishingRig, RealMedia],
) -> None:
    rig, real = real_rig
    account = await rig.connect(Platform.FACEBOOK)

    with pytest.raises(PublicationTargetsInvalidError):
        await rig.create([rig.target(Platform.FACEBOOK, account, aspect=Aspect.SQUARE)])

    assert real.dispatched.ids == []
    assert await rig.wallet() == (FUNDS, 0)
