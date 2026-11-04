from collections.abc import Awaitable, Callable

import pytest
from tests.fakes.platforms.cdn import CDN_HOST
from tests.integration.publishing.support import (
    ARTICLE_HTML,
    ARTICLE_MARKDOWN,
    FUNDS,
    JOB_TITLE,
    MASTER_CAPTION,
    PLATFORM_PRICE,
    POSTER,
    PublishingRig,
    digest,
)

from motionile.modules.publishing.domain import Platform, TargetStatus
from motionile.modules.publishing.publication_schemas import TargetView

type Check = Callable[[PublishingRig, TargetView], Awaitable[None]]


async def check_youtube(rig: PublishingRig, target: TargetView) -> None:
    assert target.external_post_id is not None
    video = rig.world.google.videos[target.external_post_id]
    assert video.sha256 == rig.media.asset.sha256
    assert video.title == JOB_TITLE
    assert MASTER_CAPTION in video.description
    assert "#tcp" in video.description
    assert (video.privacy_status, video.made_for_kids, video.category_id) == ("private", False, "27")
    assert video.thumbnail == POSTER
    assert target.external_url == f"https://www.youtube.com/watch?v={video.id}"
    assert "captions_scope_missing" in target.warnings


async def check_linkedin(rig: PublishingRig, target: TargetView) -> None:
    assert target.external_post_id is not None
    post = rig.world.linkedin.posts[target.external_post_id]
    upload = rig.world.linkedin.uploads[post.video_urn]
    assembled = b"".join(upload.data[index] for index in sorted(upload.data))
    assert digest(assembled) == rig.media.asset.sha256
    assert (post.visibility, post.author, post.title) == ("PUBLIC", "urn:li:person:member-1001", JOB_TITLE)
    assert post.commentary.startswith(MASTER_CAPTION)
    assert "#networking" in post.commentary


async def check_instagram(rig: PublishingRig, target: TargetView) -> None:
    assert target.external_post_id is not None
    media = rig.world.graph.media[target.external_post_id]
    container = rig.world.graph.containers[media.container_id]
    assert container.values["media_type"] == "REELS"
    assert container.values["video_url"].startswith(f"https://{CDN_HOST}/")
    assert container.fetched is not None
    assert digest(container.fetched) == rig.media.asset.sha256
    assert container.values["caption"].startswith(MASTER_CAPTION)
    assert "#tcp" in container.values["caption"]
    assert target.external_url == media.permalink


async def check_facebook(rig: PublishingRig, target: TargetView) -> None:
    assert target.external_post_id is not None
    reel = rig.world.graph.reels[target.external_post_id]
    assert reel.fetched is not None
    assert digest(reel.fetched) == rig.media.asset.sha256
    assert reel.published
    assert reel.description.startswith(MASTER_CAPTION)
    assert target.external_url == f"https://www.facebook.com/reel/{reel.video_id}/"


async def check_threads(rig: PublishingRig, target: TargetView) -> None:
    assert target.external_post_id is not None
    post = rig.world.threads.posts[target.external_post_id]
    container = next(item for item in rig.world.threads.containers.values() if item.published)
    assert container.fetched is not None
    assert digest(container.fetched) == rig.media.asset.sha256
    assert post.text == MASTER_CAPTION
    assert container.values["topic_tag"] == "tcp"
    assert target.external_url == post.permalink


async def check_x(rig: PublishingRig, target: TargetView) -> None:
    assert target.external_post_id is not None
    tweet = rig.world.x.tweets[target.external_post_id]
    upload = rig.world.x.uploads[tweet.media_id]
    assembled = b"".join(upload.segments[index] for index in sorted(upload.segments))
    assert digest(assembled) == rig.media.asset.sha256
    assert tweet.text.startswith(MASTER_CAPTION)
    assert "#tcp" in tweet.text
    assert tweet.made_with_ai is True
    assert target.external_url == f"https://x.com/motionile_x/status/{tweet.id}"


async def check_tiktok(rig: PublishingRig, target: TargetView) -> None:
    publish = next(iter(rig.world.tiktok.publishes.values()))
    assert digest(publish.data) == rig.media.asset.sha256
    assert publish.post_info["privacy_level"] == "SELF_ONLY"
    assert publish.post_info["title"].startswith(MASTER_CAPTION)
    assert publish.chunk_count == 3
    assert target.external_post_id == publish.id


async def check_devto(rig: PublishingRig, target: TargetView) -> None:
    article = rig.world.devto.articles[0]
    assert (article.title, article.published, article.tags) == (JOB_TITLE, True, ["tcp", "networking"])
    assert ARTICLE_MARKDOWN.strip() in article.body_markdown
    assert target.external_url == article.url


async def check_hashnode(rig: PublishingRig, target: TargetView) -> None:
    post = rig.world.hashnode.posts[0]
    assert (post.title, post.published) == (JOB_TITLE, True)
    assert ARTICLE_MARKDOWN.strip() in post.content
    assert [tag["slug"] for tag in post.tags] == ["tcp", "networking"]
    assert target.external_url == f"https://motionile.hashnode.dev/{post.id}"


async def check_wordpress(rig: PublishingRig, target: TargetView) -> None:
    post = rig.world.wordpress.posts[0]
    assert (post.title, post.status) == (JOB_TITLE, "publish")
    assert ARTICLE_HTML in post.content
    assert sorted(rig.world.wordpress.tags.values()) == ["networking", "tcp"]
    assert post.featured_media is not None
    assert rig.world.wordpress.media == [POSTER]
    assert target.external_url == post.link


async def check_ghost(rig: PublishingRig, target: TargetView) -> None:
    post = rig.world.ghost.posts[0]
    assert (post.title, post.status) == (JOB_TITLE, "published")
    assert ARTICLE_HTML in post.html
    assert post.tags == ["tcp", "networking"]
    assert rig.world.ghost.images == [POSTER]
    assert post.feature_image is not None
    assert post.feature_image.startswith("https://ghost.example.com/content/")
    assert target.external_url == post.url


async def check_blogger(rig: PublishingRig, target: TargetView) -> None:
    assert target.external_post_id is not None
    post = rig.world.google.posts[target.external_post_id]
    assert (post.title, post.draft, post.labels) == (JOB_TITLE, False, ["tcp", "networking"])
    assert ARTICLE_HTML in post.content
    assert target.external_url == post.url


CHECKS: dict[Platform, Check] = {
    Platform.YOUTUBE: check_youtube,
    Platform.LINKEDIN: check_linkedin,
    Platform.INSTAGRAM: check_instagram,
    Platform.FACEBOOK: check_facebook,
    Platform.THREADS: check_threads,
    Platform.X: check_x,
    Platform.TIKTOK: check_tiktok,
    Platform.DEVTO: check_devto,
    Platform.HASHNODE: check_hashnode,
    Platform.WORDPRESS: check_wordpress,
    Platform.GHOST: check_ghost,
    Platform.BLOGGER: check_blogger,
}


def test_every_platform_has_a_content_check() -> None:
    assert set(CHECKS) == set(Platform)


@pytest.mark.parametrize("platform", list(Platform), ids=lambda platform: platform.value)
async def test_a_publication_reaches_the_platform_with_the_content_the_user_chose(
    rig: PublishingRig, platform: Platform
) -> None:
    account = await rig.connect(platform)
    publication_id = await rig.publish([rig.target(platform, account)])

    await rig.pump()

    view = await rig.view(publication_id)
    target = view.targets[0]
    assert view.status.value == "completed"
    assert target.status is TargetStatus.PUBLISHED
    assert target.external_post_id
    assert target.published_at is not None
    await CHECKS[platform](rig, target)


@pytest.mark.parametrize("platform", list(Platform), ids=lambda platform: platform.value)
async def test_the_target_credits_are_reserved_then_committed_exactly_once(
    rig: PublishingRig, platform: Platform
) -> None:
    account = await rig.connect(platform)
    publication_id = await rig.publish([rig.target(platform, account)])
    reserved = await rig.wallet()
    held = await rig.reservation_statuses(publication_id)

    await rig.pump()

    target = await rig.only_target(publication_id)
    assert (reserved, held) == ((FUNDS, PLATFORM_PRICE), ["active"])
    assert (target.credits_reserved, target.credits_charged) == (PLATFORM_PRICE, PLATFORM_PRICE)
    assert await rig.wallet() == (FUNDS - PLATFORM_PRICE, 0)
    assert await rig.reservation_statuses(publication_id) == ["committed"]
