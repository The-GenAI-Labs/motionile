import hashlib
from dataclasses import dataclass, field
from typing import Final

from motionile.engine.ai.storyboard_v3 import StockId, StockProviderName
from motionile.engine.media.images.fake import fake_image_bytes
from motionile.engine.media.stock.base import (
    ACCEPTED_LICENSES,
    StockDownload,
    StockHit,
    StockPage,
    StockQuery,
    StockRateLimitedError,
    StockRendition,
    StockUnavailableError,
)
from motionile.engine.media.types import StockCandidate, StockKind

FAKE_HOST: Final = "https://stock.fake.motionile.test"
FAKE_WIDTH: Final = 640
FAKE_HEIGHT: Final = 360
FAKE_VIDEO_MS: Final = 6_000
ID_DIGITS: Final = 9


def fake_stock_id(provider: StockProviderName, kind: StockKind, query: str, index: int) -> str:
    digest = hashlib.sha256(f"{provider}:{kind}:{query}:{index}".encode()).hexdigest()
    return str(int(digest[:12], 16))[:ID_DIGITS]


def fake_hit(provider: StockProviderName, kind: StockKind, stock_id: str, description: str) -> StockHit:
    license_name, license_url = ACCEPTED_LICENSES[provider]
    candidate = StockCandidate(
        provider=provider,
        stock_id=stock_id,
        kind=kind,
        preview_url=f"{FAKE_HOST}/{provider}/{stock_id}/preview.webp",
        page_url=f"{FAKE_HOST}/{provider}/{stock_id}",
        author_name=f"Fake Creator {stock_id[-3:]}",
        author_url=f"{FAKE_HOST}/{provider}/creators/{stock_id[-3:]}",
        width=FAKE_WIDTH,
        height=FAKE_HEIGHT,
        duration_ms=FAKE_VIDEO_MS if kind == "video" else None,
        license_name=license_name,
        license_url=license_url,
    )
    rendition = StockRendition(
        url=f"{FAKE_HOST}/{provider}/{stock_id}/file",
        width=FAKE_WIDTH,
        height=FAKE_HEIGHT,
        fps=30.0 if kind == "video" else None,
    )
    return StockHit(candidate=candidate, renditions=[rendition], description=description)


@dataclass
class FakeStockProvider:
    provider_name: StockProviderName = "pixabay"
    hits_per_query: int = 6
    video_clip: bytes | None = field(default=None, repr=False)
    rate_limited: bool = False
    unavailable: bool = False
    queries: list[StockQuery] = field(default_factory=list[StockQuery])
    downloads: list[str] = field(default_factory=list[str])

    @property
    def name(self) -> StockProviderName:
        return self.provider_name

    def _guard(self) -> None:
        if self.rate_limited:
            raise StockRateLimitedError(60.0)
        if self.unavailable:
            raise StockUnavailableError("fake_unavailable")

    async def search(self, query: StockQuery) -> StockPage:
        self._guard()
        self.queries.append(query)
        if query.kind == "video" and self.video_clip is None:
            return StockPage(provider=self.name, hits=[])
        hits = [
            fake_hit(self.name, query.kind, fake_stock_id(self.name, query.kind, query.text, index), query.text)
            for index in range(min(self.hits_per_query, query.per_page))
        ]
        return StockPage(provider=self.name, hits=hits)

    async def lookup(self, kind: StockKind, stock_id: StockId) -> StockHit | None:
        self._guard()
        if not stock_id.isdigit() or (kind == "video" and self.video_clip is None):
            return None
        return fake_hit(self.name, kind, stock_id, "")

    async def download(self, hit: StockHit, *, min_width: int) -> StockDownload:
        del min_width
        self._guard()
        self.downloads.append(hit.candidate.stock_id)
        if hit.candidate.kind == "video" and self.video_clip is not None:
            return StockDownload(data=self.video_clip, width=FAKE_WIDTH, height=FAKE_HEIGHT, fps=30.0)
        data = fake_image_bytes(f"{self.name}:{hit.candidate.stock_id}", "16:9")
        return StockDownload(data=data, width=FAKE_WIDTH, height=FAKE_HEIGHT, fps=None)
