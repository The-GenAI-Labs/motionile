from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr
from tests.unit.engine.media.support import RecordingLedger, Script, call_context, json_response, safe_client

from motionile.engine.media.stock.base import (
    ATTRIBUTION_LINKS,
    StockDownloadRefusedError,
    StockHit,
    StockQuery,
    StockQueryInvalidError,
    StockRateLimitedError,
    StockRendition,
    StockUnavailableError,
    attribution_text,
    choose_rendition,
    license_accepted,
    normalize_query,
)
from motionile.engine.media.stock.cache import CachedStockProvider, search_key
from motionile.engine.media.stock.catalog import StockCatalog, rank_hits
from motionile.engine.media.stock.fake import FakeStockProvider, fake_hit
from motionile.engine.media.stock.limits import InMemoryQuotaStore, LimitedStockProvider, QuotaRule
from motionile.engine.media.stock.pexels import PexelsConfig, PexelsProvider, PexelsQuota
from motionile.engine.media.stock.pixabay import PixabayConfig, PixabayProvider

PHOTOS = StockQuery(text="Mountain Lake  sunrise", kind="photo", orientation="landscape", min_width=960)
VIDEOS = StockQuery(text="ocean waves", kind="video", orientation="portrait")

PIXABAY_IMAGE = {
    "id": 195893,
    "pageURL": "https://pixabay.com/en/blossom-bloom-flower-195893/",
    "tags": "blossom, bloom, flower",
    "previewURL": "https://cdn.pixabay.com/photo/2013/10/15/09/12/flower-195893_150.jpg",
    "webformatURL": "https://pixabay.com/get/35bbf209e13e39d2_640.jpg",
    "largeImageURL": "https://pixabay.com/get/ed6a99fd0a76647_1280.jpg",
    "imageWidth": 4000,
    "imageHeight": 2250,
    "user_id": 48777,
    "user": "Josch13",
}
PIXABAY_VIDEO = {
    "id": 125,
    "pageURL": "https://pixabay.com/videos/id-125/",
    "tags": "flowers, yellow, blossom",
    "duration": 12,
    "videos": {
        "large": {"url": "", "width": 0, "height": 0, "size": 0, "thumbnail": ""},
        "medium": {
            "url": "https://cdn.pixabay.com/video/2015/08/08/125-135736646_medium.mp4",
            "width": 1920,
            "height": 1080,
            "size": 3562083,
            "thumbnail": "https://cdn.pixabay.com/video/2015/08/08/125-135736646_medium.jpg",
        },
        "tiny": {
            "url": "https://cdn.pixabay.com/video/2015/08/08/125-135736646_tiny.mp4",
            "width": 960,
            "height": 540,
            "size": 1564154,
            "thumbnail": "https://cdn.pixabay.com/video/2015/08/08/125-135736646_tiny.jpg",
        },
    },
    "user_id": 1281706,
    "user": "Coverr-Free-Footage",
}
PEXELS_PHOTO = {
    "id": 2014422,
    "width": 3024,
    "height": 3024,
    "url": "https://www.pexels.com/photo/brown-rocks-during-golden-hour-2014422/",
    "photographer": "Joey Farina",
    "photographer_url": "https://www.pexels.com/@joey",
    "alt": "Brown Rocks During Golden Hour",
    "src": {
        "original": "https://images.pexels.com/photos/2014422/pexels-photo-2014422.jpeg",
        "large2x": "https://images.pexels.com/photos/2014422/pexels-photo-2014422.jpeg?dpr=2&h=650&w=940",
        "medium": "https://images.pexels.com/photos/2014422/pexels-photo-2014422.jpeg?h=350",
    },
}
PEXELS_VIDEO = {
    "id": 2499611,
    "width": 1080,
    "height": 1920,
    "url": "https://www.pexels.com/video/2499611/",
    "image": "https://images.pexels.com/videos/2499611/free-video-2499611.jpg",
    "duration": 22,
    "user": {"id": 680589, "name": "Joey", "url": "https://www.pexels.com/@joey"},
    "video_files": [
        {
            "id": 1,
            "quality": "hd",
            "file_type": "video/mp4",
            "width": 1080,
            "height": 1920,
            "fps": 29.97,
            "link": "https://videos.pexels.com/video-files/2499611/hd.mp4",
        },
        {"id": 2, "quality": "sd", "file_type": "video/webm", "width": 540, "height": 960, "fps": 25, "link": "x"},
    ],
}


def pixabay(*responses: httpx.Response | Exception) -> tuple[PixabayProvider, Script]:
    script = Script(list(responses))
    return PixabayProvider(safe_client(script), PixabayConfig(api_key=SecretStr("pixabay-key"))), script


def pexels(*responses: httpx.Response | Exception) -> tuple[PexelsProvider, Script]:
    script = Script(list(responses))
    return PexelsProvider(safe_client(script), PexelsConfig(api_key=SecretStr("pexels-key"))), script


def test_queries_are_normalized_and_bounded() -> None:
    assert PHOTOS.text == "mountain lake sunrise"
    assert normalize_query("a\u200b  b\nc") == "a b c"
    assert len(normalize_query("x" * 300)) == 100
    with pytest.raises(StockQueryInvalidError):
        StockQuery(text=" \u200b ", kind="photo", orientation="square")
    with pytest.raises(StockQueryInvalidError):
        StockQuery(text="ok", kind="photo", orientation="square", per_page=200)


async def test_pixabay_photo_search_uses_safe_search_and_maps_the_licence() -> None:
    provider, script = pixabay(json_response({"total": 1, "totalHits": 1, "hits": [PIXABAY_IMAGE, {"id": "bad"}]}))

    page = await provider.search(PHOTOS)

    query = parse_qs(urlsplit(str(script.requests[0].url)).query)
    assert script.requests[0].url.path == "/api/"
    assert query["key"] == ["pixabay-key"]
    assert query["safesearch"] == ["true"]
    assert query["image_type"] == ["photo"]
    assert query["orientation"] == ["horizontal"]
    assert query["q"] == ["mountain lake sunrise"]
    assert query["min_width"] == ["960"]
    hit = page.hits[0]
    assert len(page.hits) == 1
    candidate = hit.candidate
    assert (candidate.provider, candidate.stock_id, candidate.kind) == ("pixabay", "195893", "photo")
    assert candidate.author_url == "https://pixabay.com/users/Josch13-48777/"
    assert license_accepted(candidate)
    assert [(rendition.width, rendition.height) for rendition in hit.renditions] == [(640, 360), (1280, 720)]
    assert hit.description == "blossom, bloom, flower"
    assert attribution_text(candidate) == "Image by Josch13 from Pixabay"


async def test_pixabay_video_search_keeps_usable_files_and_their_duration() -> None:
    provider, script = pixabay(json_response({"hits": [PIXABAY_VIDEO]}))

    page = await provider.search(VIDEOS)

    assert script.requests[0].url.path == "/api/videos/"
    assert parse_qs(urlsplit(str(script.requests[0].url)).query)["video_type"] == ["film"]
    hit = page.hits[0]
    assert hit.candidate.duration_ms == 12_000
    assert hit.candidate.preview_url.endswith("_tiny.jpg")
    assert [rendition.width for rendition in hit.renditions] == [960, 1920]
    assert attribution_text(hit.candidate) == "Video by Coverr-Free-Footage from Pixabay"


async def test_pixabay_rate_limits_carry_the_reset_seconds() -> None:
    provider, _ = pixabay(httpx.Response(429, content=b"API rate limit exceeded", headers={"X-RateLimit-Reset": "42"}))

    with pytest.raises(StockRateLimitedError) as raised:
        await provider.search(PHOTOS)

    assert raised.value.retry_after_seconds == 42.0


async def test_pixabay_lookup_by_id() -> None:
    provider, script = pixabay(json_response({"hits": [PIXABAY_IMAGE]}))

    hit = await provider.lookup("photo", "195893")

    assert hit is not None
    assert hit.candidate.stock_id == "195893"
    assert parse_qs(urlsplit(str(script.requests[0].url)).query)["id"] == ["195893"]
    assert await provider.lookup("photo", "abc") is None


async def test_pexels_photo_search_sends_the_key_header_and_tracks_the_quota() -> None:
    headers = {"X-Ratelimit-Remaining": "199", "X-Ratelimit-Reset": "1767225600"}
    provider, script = pexels(json_response({"photos": [PEXELS_PHOTO]}, headers=headers))

    page = await provider.search(PHOTOS)

    request = script.requests[0]
    assert request.headers["Authorization"] == "pexels-key"
    assert request.url.path == "/v1/search"
    assert parse_qs(request.url.query.decode())["orientation"] == ["landscape"]
    candidate = page.hits[0].candidate
    assert (candidate.author_name, candidate.page_url) == ("Joey Farina", PEXELS_PHOTO["url"])
    assert attribution_text(candidate) == "Photo by Joey Farina on Pexels"
    assert license_accepted(candidate)
    assert provider.quota == PexelsQuota(remaining=199, reset_epoch_seconds=1767225600)


async def test_pexels_video_search_keeps_mp4_files_with_their_frame_rate() -> None:
    provider, script = pexels(json_response({"videos": [PEXELS_VIDEO]}))

    page = await provider.search(VIDEOS)

    assert script.requests[0].url.path == "/v1/videos/search"
    hit = page.hits[0]
    assert [(rendition.width, rendition.fps) for rendition in hit.renditions] == [(1080, 29.97)]
    assert attribution_text(hit.candidate) == "Video by Joey on Pexels"


async def test_pexels_lookup_returns_none_for_unknown_ids() -> None:
    provider, script = pexels(httpx.Response(404, content=b"not found"))

    assert await provider.lookup("video", "123") is None
    assert script.requests[0].url.path == "/v1/videos/videos/123"


async def test_pexels_server_errors_are_unavailable() -> None:
    provider, _ = pexels(httpx.Response(502))

    with pytest.raises(StockUnavailableError):
        await provider.search(PHOTOS)


async def test_downloads_go_only_to_the_provider_hosts() -> None:
    provider, script = pexels(httpx.Response(200, content=b"jpeg-bytes"))
    hit = StockHit.model_validate(
        {
            "candidate": fake_hit("pexels", "photo", "1", "x").candidate.model_dump(),
            "renditions": [{"url": "https://images.pexels.com/photos/1/a.jpeg", "width": 2000, "height": 1000}],
        }
    )

    download = await provider.download(hit, min_width=1000)

    assert download.data == b"jpeg-bytes"
    assert "Authorization" not in script.requests[0].headers
    off_host = hit.model_copy(
        update={"renditions": [StockRendition(url="https://evil.example.com/a.jpeg", width=2000, height=1000)]}
    )
    with pytest.raises(StockDownloadRefusedError):
        await provider.download(off_host, min_width=1000)


def test_rendition_choice_prefers_the_smallest_wide_enough_file() -> None:
    renditions = [
        StockRendition(url="https://a.example/1", width=640, height=360),
        StockRendition(url="https://a.example/2", width=1920, height=1080, fps=60),
        StockRendition(url="https://a.example/3", width=1920, height=1080, fps=30),
        StockRendition(url="https://a.example/4", width=3840, height=2160),
    ]
    hit = fake_hit("pixabay", "photo", "1", "").model_copy(update={"renditions": renditions})

    assert choose_rendition(hit, min_width=1280).url == "https://a.example/3"
    assert choose_rendition(hit, min_width=8000).url == "https://a.example/4"


def test_unknown_licences_are_not_accepted() -> None:
    candidate = fake_hit("pexels", "photo", "1", "").candidate.model_copy(update={"license_name": "Editorial only"})

    assert not license_accepted(candidate)


@dataclass
class MemoryCache:
    values: dict[str, bytes] = field(default_factory=dict[str, bytes])
    ttls: dict[str, int] = field(default_factory=dict[str, int])

    async def get(self, key: str) -> bytes | None:
        return self.values.get(key)

    async def set(self, key: str, value: bytes, ttl_seconds: int) -> None:
        self.values[key] = value
        self.ttls[key] = ttl_seconds


async def test_searches_and_items_are_cached_for_a_day() -> None:
    fake = FakeStockProvider()
    cache = MemoryCache()
    cached = CachedStockProvider(fake, cache)

    first = await cached.search(PHOTOS)
    second = await cached.search(PHOTOS)
    item = await cached.lookup("photo", first.hits[0].candidate.stock_id)

    assert first == second
    assert len(fake.queries) == 1
    assert item == first.hits[0]
    assert set(cache.ttls.values()) == {86_400}
    assert search_key("pixabay", PHOTOS) != search_key("pexels", PHOTOS)


@dataclass
class Clock:
    now: float = 1_000.0

    def __call__(self) -> float:
        return self.now


async def test_the_shared_window_limits_provider_calls() -> None:
    clock = Clock()
    limited = LimitedStockProvider(
        FakeStockProvider(), InMemoryQuotaStore(clock=clock), rules=[QuotaRule(limit=2, window_seconds=60)]
    )

    await limited.search(PHOTOS)
    await limited.search(PHOTOS)
    with pytest.raises(StockRateLimitedError):
        await limited.search(PHOTOS)
    clock.now += 61
    await limited.search(PHOTOS)


async def test_a_rate_limited_provider_is_skipped_until_its_cooldown_ends() -> None:
    clock = Clock()
    fake = FakeStockProvider(provider_name="pexels", rate_limited=True)
    limited = LimitedStockProvider(fake, InMemoryQuotaStore(clock=clock), cooldown_seconds=3_600)

    with pytest.raises(StockRateLimitedError):
        await limited.search(PHOTOS)
    fake.rate_limited = False
    with pytest.raises(StockRateLimitedError) as raised:
        await limited.search(PHOTOS)
    assert raised.value.retry_after_seconds == 60.0
    clock.now += 61
    assert (await limited.search(PHOTOS)).hits


async def test_an_exhausted_monthly_quota_opens_the_circuit_until_the_reset() -> None:
    clock = Clock()
    limited = LimitedStockProvider(
        FakeStockProvider(provider_name="pexels"),
        InMemoryQuotaStore(clock=clock),
        quota=lambda: PexelsQuota(remaining=0, reset_epoch_seconds=10_000),
        wall_clock=lambda: 4_000.0,
    )

    await limited.search(PHOTOS)
    with pytest.raises(StockRateLimitedError) as raised:
        await limited.search(PHOTOS)

    assert raised.value.retry_after_seconds == 6_000.0


async def test_the_catalog_asks_pexels_only_when_pixabay_is_short_and_records_each_search() -> None:
    pixabay_fake = FakeStockProvider(provider_name="pixabay", hits_per_query=3)
    pexels_fake = FakeStockProvider(provider_name="pexels", hits_per_query=6)
    ledger = RecordingLedger()
    catalog = StockCatalog([pixabay_fake, pexels_fake], usage=ledger)

    result = await catalog.search(PHOTOS, call_context("job:s1"))

    assert len(result.hits) == 9
    assert result.searched == ("pixabay", "pexels")
    assert [link.text for link in result.attribution_links] == [
        ATTRIBUTION_LINKS["pixabay"].text,
        "Photos provided by Pexels",
    ]
    assert [usage.provider for _, usage in ledger.records] == ["pixabay", "pexels"]
    assert ledger.records[0][0].call_key == "job:s1:stock:pixabay:photo:1"
    assert ledger.records[0][1].cost_micros_usd == 0

    enough = StockCatalog([FakeStockProvider(hits_per_query=8), FakeStockProvider(provider_name="pexels")])
    assert (await enough.search(PHOTOS, None)).searched == ("pixabay",)


async def test_the_catalog_survives_a_failing_provider() -> None:
    catalog = StockCatalog([FakeStockProvider(unavailable=True), FakeStockProvider(provider_name="pexels")])

    result = await catalog.search(PHOTOS, None)

    assert (result.failed, result.searched) == (("pixabay",), ("pexels",))
    assert result.hits


async def test_the_catalog_drops_hits_the_filter_refuses() -> None:
    catalog = StockCatalog([FakeStockProvider()])

    result = await catalog.search(PHOTOS, None, accept=lambda hit: hit.candidate.stock_id.endswith("0"))

    assert all(hit.candidate.stock_id.endswith("0") for hit in result.hits)


def test_ranking_prefers_hits_that_share_query_words_and_is_stable() -> None:
    hits = [
        fake_hit("pixabay", "photo", "1", "city traffic"),
        fake_hit("pixabay", "photo", "2", "mountain lake at sunrise"),
        fake_hit("pixabay", "photo", "3", "lake"),
        fake_hit("pixabay", "photo", "4", "street"),
    ]

    ranked = [hit.candidate.stock_id for hit in rank_hits(hits, "mountain lake sunrise")]

    assert ranked == ["2", "3", "1", "4"]
