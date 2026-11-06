from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, cast
from urllib.parse import quote, urlencode

from pydantic import SecretStr, ValidationError

from motionile.core.http.safe_client import SafeHttpClient
from motionile.engine.ai.storyboard_v3 import StockId, StockProviderName
from motionile.engine.media.stock.base import (
    PIXABAY_LICENSE_NAME,
    PIXABAY_LICENSE_URL,
    StockDownload,
    StockHit,
    StockOrientation,
    StockPage,
    StockQuery,
    StockRendition,
    download_rendition,
    stock_error,
)
from motionile.engine.media.transport import JsonObject, MediaHttp, MediaHttpError
from motionile.engine.media.types import StockCandidate, StockKind

PROVIDER_NAME: Final[StockProviderName] = "pixabay"
ORIENTATIONS: Final[Mapping[StockOrientation, str]] = {
    "landscape": "horizontal",
    "portrait": "vertical",
    "square": "all",
}
IMAGE_SIZES: Final[Sequence[tuple[str, int]]] = (("webformatURL", 640), ("largeImageURL", 1280), ("fullHDURL", 1920))
VIDEO_SIZES: Final = ("tiny", "small", "medium", "large")
MS_PER_SECOND: Final = 1000
MAX_DESCRIPTION: Final = 500
RATE_LIMIT_RESET_HEADER: Final = "x-ratelimit-reset"


@dataclass(frozen=True, slots=True)
class PixabayConfig:
    api_key: SecretStr = field(repr=False)
    base_url: str = "https://pixabay.com"
    download_hosts: tuple[str, ...] = (".pixabay.com",)
    max_image_bytes: int = 20 * 1024 * 1024
    max_video_bytes: int = 120 * 1024 * 1024
    max_video_seconds: int = 120


def number(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError("expected a number")
    return int(value)


def text(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("expected text")
    return value


def scaled(width: int, height: int, longest: int) -> tuple[int, int]:
    side = max(width, height)
    if side <= longest:
        return width, height
    return max(1, round(width * longest / side)), max(1, round(height * longest / side))


def author_url(user: str, user_id: int) -> str:
    return f"https://pixabay.com/users/{quote(user, safe='')}-{user_id}/"


def candidate_fields(raw: Mapping[str, object]) -> dict[str, object]:
    user = text(raw.get("user"))
    return {
        "provider": PROVIDER_NAME,
        "stock_id": str(number(raw.get("id"))),
        "page_url": text(raw.get("pageURL")),
        "author_name": user,
        "author_url": author_url(user, number(raw.get("user_id"))),
        "license_name": PIXABAY_LICENSE_NAME,
        "license_url": PIXABAY_LICENSE_URL,
    }


def image_hit(raw: Mapping[str, object]) -> StockHit:
    width, height = number(raw.get("imageWidth")), number(raw.get("imageHeight"))
    renditions: list[StockRendition] = []
    for key, longest in IMAGE_SIZES:
        url = raw.get(key)
        if isinstance(url, str) and url:
            scaled_width, scaled_height = scaled(width, height, longest)
            renditions.append(StockRendition(url=url, width=scaled_width, height=scaled_height))
    candidate = StockCandidate.model_validate(
        {
            **candidate_fields(raw),
            "kind": "photo",
            "preview_url": text(raw.get("previewURL")),
            "width": width,
            "height": height,
        }
    )
    tags = raw.get("tags")
    return StockHit(
        candidate=candidate,
        renditions=renditions,
        description=tags[:MAX_DESCRIPTION] if isinstance(tags, str) else "",
    )


def video_renditions(raw: Mapping[str, object]) -> tuple[list[StockRendition], str | None]:
    videos = raw.get("videos")
    if not isinstance(videos, dict):
        raise ValueError("expected video files")
    files = cast("dict[str, object]", videos)
    renditions: list[StockRendition] = []
    thumbnail: str | None = None
    for size in VIDEO_SIZES:
        entry = files.get(size)
        if not isinstance(entry, dict):
            continue
        item = cast("dict[str, object]", entry)
        url = item.get("url")
        if not isinstance(url, str) or not url:
            continue
        renditions.append(StockRendition(url=url, width=number(item.get("width")), height=number(item.get("height"))))
        preview = item.get("thumbnail")
        if thumbnail is None and isinstance(preview, str) and preview:
            thumbnail = preview
    return renditions, thumbnail


def video_hit(raw: Mapping[str, object], max_seconds: int) -> StockHit:
    renditions, thumbnail = video_renditions(raw)
    if not renditions or thumbnail is None:
        raise ValueError("the video has no usable files")
    duration = number(raw.get("duration"))
    if not 1 <= duration <= max_seconds:
        raise ValueError("the video is too long")
    largest = max(renditions, key=lambda rendition: rendition.width)
    candidate = StockCandidate.model_validate(
        {
            **candidate_fields(raw),
            "kind": "video",
            "preview_url": thumbnail,
            "width": largest.width,
            "height": largest.height,
            "duration_ms": duration * MS_PER_SECOND,
        }
    )
    tags = raw.get("tags")
    return StockHit(
        candidate=candidate,
        renditions=renditions,
        description=tags[:MAX_DESCRIPTION] if isinstance(tags, str) else "",
    )


def parse_hits(body: JsonObject, kind: StockKind, max_seconds: int) -> list[StockHit]:
    raw_hits = body.get("hits")
    if not isinstance(raw_hits, list):
        return []
    hits: list[StockHit] = []
    for raw in cast("list[object]", raw_hits):
        if not isinstance(raw, dict):
            continue
        entry = cast("dict[str, object]", raw)
        try:
            hits.append(image_hit(entry) if kind == "photo" else video_hit(entry, max_seconds))
        except (ValueError, ValidationError):
            continue
    return hits


class PixabayProvider:
    def __init__(self, http: SafeHttpClient, config: PixabayConfig) -> None:
        self._http = MediaHttp(http, PROVIDER_NAME, retry_after_header=RATE_LIMIT_RESET_HEADER)
        self._config = config

    def __repr__(self) -> str:
        return "PixabayProvider()"

    @property
    def name(self) -> StockProviderName:
        return PROVIDER_NAME

    def _url(self, kind: StockKind, parameters: Mapping[str, str]) -> str:
        path = "/api/" if kind == "photo" else "/api/videos/"
        query = {"key": self._config.api_key.get_secret_value(), **parameters}
        return f"{self._config.base_url.rstrip('/')}{path}?{urlencode(query)}"

    def search_parameters(self, query: StockQuery) -> dict[str, str]:
        parameters = {
            "q": query.text,
            "safesearch": "true",
            "orientation": ORIENTATIONS[query.orientation],
            "min_width": str(query.min_width),
            "min_height": str(query.min_height),
            "page": str(query.page),
            "per_page": str(query.per_page),
        }
        if query.kind == "photo":
            parameters["image_type"] = "photo"
        else:
            parameters["video_type"] = "film"
        return parameters

    async def _hits(self, kind: StockKind, parameters: Mapping[str, str]) -> list[StockHit]:
        try:
            body, _ = await self._http.json("GET", self._url(kind, parameters), headers={"Accept": "application/json"})
        except MediaHttpError as error:
            raise stock_error(error) from None
        return parse_hits(body, kind, self._config.max_video_seconds)

    async def search(self, query: StockQuery) -> StockPage:
        hits = await self._hits(query.kind, self.search_parameters(query))
        return StockPage(provider=PROVIDER_NAME, hits=hits[: query.per_page])

    async def lookup(self, kind: StockKind, stock_id: StockId) -> StockHit | None:
        if not stock_id.isdigit():
            return None
        hits = await self._hits(kind, {"id": stock_id, "safesearch": "true"})
        return next((hit for hit in hits if hit.candidate.stock_id == stock_id), None)

    async def download(self, hit: StockHit, *, min_width: int) -> StockDownload:
        limit = self._config.max_image_bytes if hit.candidate.kind == "photo" else self._config.max_video_bytes
        return await download_rendition(
            self._http, hit, min_width=min_width, hosts=self._config.download_hosts, max_bytes=limit
        )
