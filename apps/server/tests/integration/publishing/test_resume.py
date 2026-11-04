from collections import Counter
from uuid import UUID

import pytest
from tests.fakes.platforms import articles, google, linkedin, tiktok, x
from tests.fakes.platforms.wire import FakePlatform, WorkerKilledError, killing_worker
from tests.integration.publishing.support import FUNDS, PLATFORM_PRICE, VIDEO_SIZE, PublishingRig, digest

from motionile.modules.publishing.domain import Platform, TargetStatus
from motionile.modules.publishing.publication_schemas import TargetView

YOUTUBE_CHUNK = 8 * 1024 * 1024
X_SEGMENT = 4 * 1024 * 1024
LINKEDIN_PART = 4 * 1024 * 1024
TIKTOK_CHUNK = 10_000_000


async def publish_and_kill(
    rig: PublishingRig, platform: Platform, fake: FakePlatform, operation: str, skip: int
) -> tuple[UUID, TargetView]:
    account = await rig.connect(platform)
    fake.faults.inject(operation, killing_worker(), after_effect=True, skip=skip)
    publication_id = await rig.publish([rig.target(platform, account)])
    item = rig.first("run")
    with pytest.raises(WorkerKilledError):
        await rig.execute(item)
    interrupted = await rig.only_target(publication_id)
    rig.dispatch.queue.append(item)
    return publication_id, interrupted


async def test_a_youtube_upload_killed_mid_chunk_continues_from_what_the_platform_holds(rig: PublishingRig) -> None:
    publication_id, interrupted = await publish_and_kill(
        rig, Platform.YOUTUBE, rig.world.google, google.OP_CHUNK, skip=1
    )
    checkpoint = await rig.scalar(
        "SELECT (state -> 'upload' ->> 'bytesSent')::bigint FROM publication_targets WHERE id = :id", id=interrupted.id
    )

    await rig.pump()

    done = await rig.only_target(publication_id)
    session = next(iter(rig.world.google.sessions.values()))
    assert interrupted.status is TargetStatus.UPLOADING
    assert checkpoint == YOUTUBE_CHUNK
    assert (done.status, done.attempts) == (TargetStatus.PUBLISHED, 1)
    assert rig.world.google.bytes_received == VIDEO_SIZE
    assert [start for start, _ in session.chunks] == [0, YOUTUBE_CHUNK, 2 * YOUTUBE_CHUNK, 3 * YOUTUBE_CHUNK]
    assert rig.media.streams[0].offsets == [0]
    assert rig.media.streams[1].offsets == [2 * YOUTUBE_CHUNK]
    assert rig.world.google.videos[done.external_post_id or ""].sha256 == rig.media.asset.sha256


async def test_an_x_upload_killed_mid_segment_resumes_at_the_checkpoint_segment(rig: PublishingRig) -> None:
    publication_id, interrupted = await publish_and_kill(rig, Platform.X, rig.world.x, x.OP_APPEND, skip=2)
    checkpoint = await rig.scalar(
        "SELECT (state -> 'upload' -> 'state' ->> 'nextSegment')::int FROM publication_targets WHERE id = :id",
        id=interrupted.id,
    )

    await rig.pump()

    done = await rig.only_target(publication_id)
    sends = Counter(index for _, index in rig.world.x.append_log)
    assert interrupted.status is TargetStatus.UPLOADING
    assert checkpoint == 2
    assert done.status is TargetStatus.PUBLISHED
    assert sends[0] == sends[1] == 1
    assert sends[2] == 2
    assert all(sends[index] == 1 for index in range(3, 8))
    assert len(rig.world.x.tweets) == 1
    upload = next(iter(rig.world.x.uploads.values()))
    assert digest(b"".join(upload.segments[index] for index in sorted(upload.segments))) == rig.media.asset.sha256
    assert len(rig.world.x.calls("POST", "/2/media/upload/initialize")) == 1


async def test_a_tiktok_upload_killed_mid_chunk_asks_the_platform_where_to_continue(rig: PublishingRig) -> None:
    publication_id, interrupted = await publish_and_kill(
        rig, Platform.TIKTOK, rig.world.tiktok, tiktok.OP_CHUNK, skip=1
    )
    checkpoint = await rig.scalar(
        "SELECT (state -> 'upload' -> 'state' ->> 'nextChunk')::int FROM publication_targets WHERE id = :id",
        id=interrupted.id,
    )

    await rig.pump()

    done = await rig.only_target(publication_id)
    publish = next(iter(rig.world.tiktok.publishes.values()))
    assert interrupted.status is TargetStatus.UPLOADING
    assert checkpoint == 1
    assert done.status is TargetStatus.PUBLISHED
    assert rig.world.tiktok.bytes_received == VIDEO_SIZE
    assert [first for _, first, _ in rig.world.tiktok.chunk_log] == [0, TIKTOK_CHUNK, 2 * TIKTOK_CHUNK]
    assert digest(publish.data) == rig.media.asset.sha256
    assert len(rig.world.tiktok.calls("POST", "/v2/post/publish/video/init/")) == 1


async def test_a_linkedin_upload_killed_mid_part_resumes_with_the_remaining_parts(rig: PublishingRig) -> None:
    publication_id, interrupted = await publish_and_kill(
        rig, Platform.LINKEDIN, rig.world.linkedin, linkedin.OP_PART, skip=2
    )
    saved = await rig.scalar(
        "SELECT jsonb_array_length(state -> 'upload' -> 'state' -> 'etags') FROM publication_targets WHERE id = :id",
        id=interrupted.id,
    )

    await rig.pump()

    done = await rig.only_target(publication_id)
    sends = Counter(index for _, index in rig.world.linkedin.part_requests)
    assert interrupted.status is TargetStatus.UPLOADING
    assert saved == 2
    assert done.status is TargetStatus.PUBLISHED
    assert sends[0] == sends[1] == 1
    assert sends[2] == 2
    assert all(sends[index] == 1 for index in range(3, 8))
    assert len(rig.world.linkedin.calls("POST", "/rest/videos")) == 2
    upload = next(iter(rig.world.linkedin.uploads.values()))
    assert upload.finalize_calls == 1
    assert digest(b"".join(upload.data[index] for index in sorted(upload.data))) == rig.media.asset.sha256


async def test_a_worker_killed_while_the_post_is_being_created_hands_the_target_to_the_status_check(
    rig: PublishingRig,
) -> None:
    publication_id, interrupted = await publish_and_kill(
        rig, Platform.DEVTO, rig.world.devto, articles.OP_DEVTO_CREATE, skip=0
    )

    await rig.pump()

    done = await rig.only_target(publication_id)
    assert interrupted.status is TargetStatus.PUBLISHING
    assert done.status is TargetStatus.PUBLISHED
    assert done.resolution is not None
    assert done.resolution.value == "fetch_status"
    assert len(rig.world.devto.articles) == 1
    assert len(rig.world.devto.calls("POST", "/api/articles")) == 1
    assert await rig.wallet() == (FUNDS - PLATFORM_PRICE, 0)
