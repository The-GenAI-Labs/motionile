import pytest
from tests.fakes.platforms import google
from tests.integration.publishing.scenarios import ARTICLE_PLATFORMS, rejected
from tests.integration.publishing.support import PublishingRig

from motionile.modules.publishing.domain import Platform, TargetStatus

BLOG_NAMES = [platform.value for platform in ARTICLE_PLATFORMS]


def article_body(rig: PublishingRig, platform: Platform) -> str:
    world = rig.world
    return {
        Platform.DEVTO: lambda: world.devto.articles[0].body_markdown,
        Platform.HASHNODE: lambda: world.hashnode.posts[0].content,
        Platform.WORDPRESS: lambda: world.wordpress.posts[0].content,
        Platform.GHOST: lambda: world.ghost.posts[0].html,
        Platform.BLOGGER: lambda: next(iter(world.google.posts.values())).content,
    }[platform]()


async def embed_state(rig: PublishingRig, target_id: object) -> dict[str, object]:
    rows = await rig.rows("SELECT state -> 'embed' AS embed FROM publication_targets WHERE id = :id", id=target_id)
    return dict(rows[0]["embed"])


def share_page(rig: PublishingRig) -> str:
    return f"https://motionile.test/v/share-{str(rig.job.id)[-6:]}"


@pytest.mark.parametrize("platform", ARTICLE_PLATFORMS, ids=BLOG_NAMES)
async def test_a_blog_waits_for_the_youtube_video_and_embeds_its_live_url(
    rig: PublishingRig, platform: Platform
) -> None:
    youtube = await rig.connect(Platform.YOUTUBE)
    blog = await rig.connect(platform)
    publication_id = await rig.publish([rig.target(Platform.YOUTUBE, youtube), rig.target(platform, blog)])
    view = await rig.view(publication_id)
    video_target = next(item for item in view.targets if item.platform is Platform.YOUTUBE)
    blog_target = next(item for item in view.targets if item.platform is platform)
    queued = {item.target_id for item in rig.dispatch.queue}

    await rig.pump()

    done = await rig.view(publication_id)
    video = next(iter(rig.world.google.videos.values()))
    watch_url = f"https://www.youtube.com/watch?v={video.id}"
    state = await embed_state(rig, blog_target.id)
    assert blog_target.depends_on == [video_target.id]
    assert queued == {video_target.id}
    assert all(item.status is TargetStatus.PUBLISHED for item in done.targets)
    assert video.id in article_body(rig, platform)
    assert state["source"] == "video"
    assert state["url"] == watch_url
    assert rig.shares.calls == []


@pytest.mark.parametrize("platform", ARTICLE_PLATFORMS, ids=BLOG_NAMES)
async def test_a_blog_falls_back_to_the_public_share_page_when_youtube_fails(
    rig: PublishingRig, platform: Platform
) -> None:
    youtube = await rig.connect(Platform.YOUTUBE)
    blog = await rig.connect(platform)
    rig.world.google.faults.inject(google.OP_INIT, rejected(Platform.YOUTUBE))
    publication_id = await rig.publish([rig.target(Platform.YOUTUBE, youtube), rig.target(platform, blog)])

    await rig.pump(advance=True)

    done = await rig.view(publication_id)
    blog_target = next(item for item in done.targets if item.platform is platform)
    assert next(item for item in done.targets if item.platform is Platform.YOUTUBE).status is TargetStatus.FAILED
    assert blog_target.status is TargetStatus.PUBLISHED
    assert share_page(rig) in article_body(rig, platform)
    assert (await embed_state(rig, blog_target.id))["source"] == "share"
    assert rig.shares.calls == [(rig.job.id, False)]
    assert len(rig.world.google.videos) == 0


@pytest.mark.parametrize("platform", ARTICLE_PLATFORMS, ids=BLOG_NAMES)
async def test_a_blog_without_a_youtube_target_embeds_the_share_page(rig: PublishingRig, platform: Platform) -> None:
    blog = await rig.connect(platform)
    publication_id = await rig.publish([rig.target(platform, blog)])

    await rig.pump()

    target = await rig.only_target(publication_id)
    assert target.status is TargetStatus.PUBLISHED
    assert target.depends_on == []
    assert share_page(rig) in article_body(rig, platform)
    assert rig.shares.calls == [(rig.job.id, False)]


async def test_the_owners_indexing_choice_is_passed_when_the_share_page_is_created(rig: PublishingRig) -> None:
    blog = await rig.connect(Platform.DEVTO)
    settings = {"status": "published", "shareAllowIndexing": True}
    await rig.publish([rig.target(Platform.DEVTO, blog, settings=settings)])

    await rig.pump()

    assert rig.shares.calls == [(rig.job.id, True)]


async def test_a_blog_that_opts_out_of_the_video_embeds_nothing_and_creates_no_share_page(
    rig: PublishingRig,
) -> None:
    blog = await rig.connect(Platform.DEVTO)
    youtube = await rig.connect(Platform.YOUTUBE)
    settings = {"status": "published", "embedVideo": False}
    publication_id = await rig.publish(
        [rig.target(Platform.YOUTUBE, youtube), rig.target(Platform.DEVTO, blog, settings=settings)]
    )
    view = await rig.view(publication_id)

    await rig.pump()

    body = article_body(rig, Platform.DEVTO)
    assert next(item for item in view.targets if item.platform is Platform.DEVTO).depends_on == []
    assert "youtube" not in body.lower()
    assert share_page(rig) not in body
    assert rig.shares.calls == []


async def test_the_canonical_address_can_be_the_share_page_or_an_explicit_address(rig: PublishingRig) -> None:
    devto = await rig.connect(Platform.DEVTO)
    ghost = await rig.connect(Platform.GHOST)
    explicit = "https://example.com/original-post"
    await rig.publish(
        [
            rig.target(Platform.DEVTO, devto, settings={"status": "published", "canonicalToShare": True}),
            rig.target(Platform.GHOST, ghost, settings={"status": "published", "canonicalUrl": explicit}),
        ]
    )

    await rig.pump()

    assert rig.world.devto.articles[0].canonical_url == share_page(rig)
    assert rig.world.ghost.posts[0].canonical_url == explicit


async def test_a_draft_blog_post_is_created_as_a_draft_with_the_same_embed(rig: PublishingRig) -> None:
    blog = await rig.connect(Platform.WORDPRESS)
    publication_id = await rig.publish([rig.target(Platform.WORDPRESS, blog, settings={"status": "draft"})])

    await rig.pump()

    assert (await rig.only_target(publication_id)).status is TargetStatus.PUBLISHED
    assert rig.world.wordpress.posts[0].status == "draft"
    assert share_page(rig) in article_body(rig, Platform.WORDPRESS)
