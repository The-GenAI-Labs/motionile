import pytest
from tests.fakes.publishing import USER
from tests.unit.modules.publishing.engine_support import create, funded_rig, started

from motionile.modules.publishing.article_embed import place_video
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.providers import Stage

YOUTUBE = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
MARKDOWN = "Intro\n\n[[motionile:video]]\n\nBody"
HTML = '<p>Intro</p><div data-motionile-video="placeholder"></div><p>Body</p>'
ARTICLE = {"markdown": MARKDOWN, "html": HTML, "title": "T"}


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        (Platform.DEVTO, "{% embed https://www.youtube.com/watch?v=dQw4w9WgXcQ %}"),
    ],
)
def test_markdown_platforms_get_their_native_embed_tag(platform: Platform, expected: str) -> None:
    article, placed = place_video(ARTICLE, platform, YOUTUBE, {})

    assert placed
    assert article["markdown"] == f"Intro\n\n{expected}\n\nBody"
    assert "[[motionile:video]]" not in str(article["markdown"])


def test_hashnode_gets_a_plain_link_unless_the_native_style_is_chosen() -> None:
    by_default, placed = place_video(ARTICLE, Platform.HASHNODE, YOUTUBE, {})
    explicit_link, _ = place_video(ARTICLE, Platform.HASHNODE, YOUTUBE, {"embed_style": "link"})
    native, _ = place_video(ARTICLE, Platform.HASHNODE, YOUTUBE, {"embed_style": "native"})

    link = f"Intro\n\n[Watch the video]({YOUTUBE})\n\nBody"
    assert placed
    assert by_default["markdown"] == link
    assert explicit_link["markdown"] == link
    assert native["markdown"] == f"Intro\n\n%[{YOUTUBE}]\n\nBody"


def test_devto_stays_native_unless_the_link_style_is_chosen() -> None:
    default, _ = place_video(ARTICLE, Platform.DEVTO, YOUTUBE, {})
    link, _ = place_video(ARTICLE, Platform.DEVTO, YOUTUBE, {"embed_style": "link"})

    assert "{% embed" in str(default["markdown"])
    assert "Watch the video" not in str(default["markdown"])
    assert "Watch the video" in str(link["markdown"])


@pytest.mark.parametrize(
    ("platform", "marker"),
    [
        (Platform.BLOGGER, "<iframe"),
        (Platform.GHOST, "kg-card kg-embed-card"),
        (Platform.WORDPRESS, "wp-block-embed-youtube"),
    ],
)
def test_html_platforms_get_their_native_embed_markup(platform: Platform, marker: str) -> None:
    article, placed = place_video(ARTICLE, platform, YOUTUBE, {})

    assert placed
    assert marker in str(article["html"])
    assert "data-motionile-video" not in str(article["html"])
    assert str(article["html"]).startswith("<p>Intro</p>")


def test_a_link_style_or_a_non_youtube_address_becomes_a_plain_link_in_each_format() -> None:
    link, _ = place_video(ARTICLE, Platform.DEVTO, YOUTUBE, {"embed_style": "link"})
    share, _ = place_video(ARTICLE, Platform.WORDPRESS, "https://motionile.test/v/abc?x=1&y=2", {})

    assert "[Watch the video](https://www.youtube.com/watch?v=dQw4w9WgXcQ)" in str(link["markdown"])
    assert '<p><a href="https://motionile.test/v/abc?x=1&amp;y=2">Watch the video</a></p>' in str(share["html"])


def test_without_a_usable_address_the_placeholder_is_removed_in_both_formats() -> None:
    for url in (None, "http://insecure.example/v", "javascript:alert(1)"):
        article, placed = place_video(ARTICLE, Platform.DEVTO, url, {})
        assert placed
        assert "motionile:video" not in str(article["markdown"])
        assert "data-motionile-video" not in str(article["html"])


def test_an_article_without_a_placeholder_is_left_alone() -> None:
    plain = {"markdown": "Just text", "title": "T"}

    article, placed = place_video(plain, Platform.DEVTO, YOUTUBE, {})

    assert (article, placed) == (plain, False)


async def test_the_runner_places_the_live_video_url_into_the_article_once() -> None:
    rig, view = await started(
        (Platform.YOUTUBE, Platform.DEVTO),
        article=ARTICLE,
    )
    blog = next(t.id for t in view.targets if t.platform is Platform.DEVTO)
    youtube = next(t.id for t in view.targets if t.platform is Platform.YOUTUBE)

    await rig.pump()

    request = rig.script.requests[-1]
    assert request.article is not None
    link = f"[Watch the video]({rig.target(youtube).external_url})"
    assert link in str(request.article["markdown"])
    assert request.embed_url is None
    assert rig.target(blog).article == ARTICLE
    assert rig.target(blog).status == "published"


async def test_the_runner_falls_back_to_the_share_page_inside_the_article() -> None:
    rig, view = await started((Platform.DEVTO,), article=ARTICLE)

    await rig.pump()

    request = rig.script.requests[-1]
    assert request.article is not None
    assert f"https://motionile.test/v/share-{str(view.job_id)[-6:]}" in str(request.article["html"])
    assert request.embed_url is None


async def test_the_runner_removes_the_placeholder_when_the_blog_opts_out_of_the_video() -> None:
    rig, _ = await started((Platform.DEVTO,), article=ARTICLE, settings={"embedVideo": False})

    await rig.pump()

    request = rig.script.requests[-1]
    assert request.article is not None
    assert request.article["markdown"] == "Intro\n\n\n\nBody"
    assert "data-motionile-video" not in str(request.article["html"])


async def test_an_article_without_a_placeholder_keeps_the_provider_embed() -> None:
    rig = await funded_rig((Platform.DEVTO,))
    job = rig.add_job()
    account = rig.add_account(Platform.DEVTO)
    view = await create(rig, job, [account], aspect="16:9", article={"markdown": "Plain", "title": "T"})
    await rig.flow.publish(USER, view.id)

    await rig.pump()

    request = rig.script.requests[-1]
    assert request.embed_url is not None
    assert request.article == {"markdown": "Plain", "title": "T"}
    assert Stage.PUBLISH in rig.script.calls
