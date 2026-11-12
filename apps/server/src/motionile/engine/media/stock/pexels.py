from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, cast
from urllib.parse import urlencode

from pydantic import SecretStr, ValidationError

from motionile.core.http.safe_client import SafeHttpClient, SafeResponse
from motionile.engine.ai.storyboard_v3 import StockId, StockProviderName
from motionile.engine.media.stock.base import (
    PEXELS_LICENSE_NAME,
    PEXELS_LICENSE_URL,
    StockDownload,
    StockHit,
    StockPage,
    StockQuery,
    StockRendition,
    download_rendition,
    stock_error,
)
from motionile.engine.media.transport import JsonObject, MediaHttp, MediaHttpError, json_object
from motionile.engine.media.types import StockCandidate, StockKind

PROVIDER_NAME: Final[StockProviderName] = "pexels"
MP4_TYPE: Final = "video/mp4"
MS_PER_SECOND: Final = 1000
MAX_DESCRIPTION: Final = 500
LARGE2X_BOX: Final = (1880, 1300)
HTTP_NOT_FOUND: Final = 404
REMAINING_HEADER: Final = "x-ratelimit-remaining"
RESET_HEADER: Final = "x-ratelimit-reset"


@dataclass(frozen=True, slots=True)
class PexelsConfig:
    api_key: SecretStr = field(repr=False)
    base_url: str = "https://api.pexels.com"
    download_hosts: tuple[str, ...] = (".pexels.com",)
    max_image_bytes: int = 20 * 1024 * 1024
    max_video_bytes: int = 120 * 1024 * 1024
    max_video_seconds: int = 120


@dataclass(frozen=True, slots=True)
class PexelsQuota:
    remaining: int
    reset_epoch_seconds: int


def number(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError("expected a number")
    return int(value)


def text(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("expected text")
    return value


def mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError("expected an object")
    return cast("dict[str, object]", value)


def fitted(width: int, height: int, box: tuple[int, int]) -> tuple[int, int]:
    scale = min(box[0] / width, box[1] / height, 1.0)
    return max(1, round(width * scale)), max(1, round(height * scale))


def description_of(raw: Mapping[str, object]) -> str:
    alt = raw.get("alt")
    return alt[:MAX_DESCRIPTION] if isinstance(alt, str) else ""


def photo_hit(raw: Mapping[str, object]) -> StockHit:
    width, height = number(raw.get("width")), number(raw.get("height"))
    sources = mapping(raw.get("src"))
    renditions = [StockRendition(url=text(sources.get("original")), width=width, height=height)]
    large = sources.get("large2x")
    if isinstance(large, str) and large:
        large_width, large_height = fitted(width, height, LARGE2X_BOX)
        renditions.append(StockRendition(url=large, width=large_width, height=large_height))
    candidate = StockCandidate.model_validate(
        {
            "provider": PROVIDER_NAME,
            "stock_id": str(number(raw.get("id"))),
            "kind": "photo",
            "preview_url": text(sources.get("medium")),
            "page_url": text(raw.get("url")),
            "author_name": text(raw.get("photographer")),
            "author_url": text(raw.get("photographer_url")),
            "width": width,
            "height": height,
            "license_name": PEXELS_LICENSE_NAME,
            "license_url": PEXELS_LICENSE_URL,
        }
    )
    return StockHit(candidate=candidate, renditions=renditions, description=description_of(raw))


def video_files(raw: Mapping[str, object]) -> list[StockRendition]:
    files = raw.get("video_files")
    if not isinstance(files, list):
        return []
    renditions: list[StockRendition] = []
    for entry in cast("list[object]", files):
        if not isinstance(entry, dict):
            continue
        item = cast("dict[str, object]", entry)
        link, width, height = item.get("link"), item.get("width"), item.get("height")
        if item.get("file_type") != MP4_TYPE or not isinstance(link, str) or width is None or height is None:
            continue
        fps = item.get("fps")
        rate = float(fps) if isinstance(fps, int | float) and not isinstance(fps, bool) and fps > 0 else None
        try:
            renditions.append(StockRendition(url=link, width=number(width), height=number(height), fps=rate))
        except (ValueError, ValidationError):
            continue
    return renditions


def video_hit(raw: Mapping[str, object], max_seconds: int) -> StockHit:
    renditions = video_files(raw)
    if not renditions:
        raise ValueError("the video has no MP4 files")
    duration = number(raw.get("duration"))
    if not 1 <= duration <= max_seconds:
        raise ValueError("the video is too long")
    user = mapping(raw.get("user"))
    candidate = StockCandidate.model_validate(
        {
            "provider": PROVIDER_NAME,
            "stock_id": str(number(raw.get("id"))),
            "kind": "video",
            "preview_url": text(raw.get("image")),
            "page_url": text(raw.get("url")),
            "author_name": text(user.get("name")),
            "author_url": text(user.get("url")),
            "width": number(raw.get("width")),
            "height": number(raw.get("height")),
            "duration_ms": duration * MS_PER_SECOND,
            "license_name": PEXELS_LICENSE_NAME,
            "license_url": PEXELS_LICENSE_URL,
        }
    )
    return StockHit(candidate=candidate, renditions=renditions, description=description_of(raw))


def parse_hit(raw: object, kind: StockKind, max_seconds: int) -> StockHit | None:
    if not isinstance(raw, dict):
        return None
    entry = cast("dict[str, object]", raw)
    try:
        return photo_hit(entry) if kind == "photo" else video_hit(entry, max_seconds)
    except (ValueError, ValidationError):
        return None


def parse_hits(body: JsonObject, kind: StockKind, max_seconds: int) -> list[StockHit]:
    raw_items = body.get("photos" if kind == "photo" else "videos")
    if not isinstance(raw_items, list):
        return []
    parsed = (parse_hit(raw, kind, max_seconds) for raw in cast("list[object]", raw_items))
    return [hit for hit in parsed if hit is not None]


def quota_of(response: SafeResponse) -> PexelsQuota | None:
    remaining, reset = response.headers.get(REMAINING_HEADER), response.headers.get(RESET_HEADER)
    if remaining is None or reset is None or not remaining.isdigit() or not reset.isdigit():
        return None
    return PexelsQuota(remaining=int(remaining), reset_epoch_seconds=int(reset))


class PexelsProvider:
    def __init__(self, http: SafeHttpClient, config: PexelsConfig) -> None:
        self._http = MediaHttp(http, PROVIDER_NAME)
        self._config = config
        self._quota: PexelsQuota | None = None

    def __repr__(self) -> str:
        return "PexelsProvider()"

    @property
    def name(self) -> StockProviderName:
        return PROVIDER_NAME

    @property
    def quota(self) -> PexelsQuota | None:
        return self._quota

    def _headers(self) -> dict[str, str]:
        return {"Authorization": self._config.api_key.get_secret_value(), "Accept": "application/json"}

    def search_url(self, query: StockQuery) -> str:
        path = "/v1/search" if query.kind == "photo" else "/v1/videos/search"
        parameters = {
            "query": query.text,
            "orientation": query.orientation,
            "page": str(query.page),
            "per_page": str(query.per_page),
        }
        return f"{self._config.base_url.rstrip('/')}{path}?{urlencode(parameters)}"

    async def _get(self, url: str, *, accepted: tuple[int, ...] = ()) -> SafeResponse:
        try:
            response = await self._http.request("GET", url, headers=self._headers(), accepted_statuses=accepted)
        except MediaHttpError as error:
            raise stock_error(error) from None
        observed = quota_of(response)
        if observed is not None:
            self._quota = observed
        return response

    @staticmethod
    def _body(response: SafeResponse) -> JsonObject:
        try:
            return json_object(response, PROVIDER_NAME)
        except MediaHttpError as error:
            raise stock_error(error) from None

    async def search(self, query: StockQuery) -> StockPage:
        body = self._body(await self._get(self.search_url(query)))
        hits = parse_hits(body, query.kind, self._config.max_video_seconds)
        return StockPage(provider=PROVIDER_NAME, hits=hits[: query.per_page])

    async def lookup(self, kind: StockKind, stock_id: StockId) -> StockHit | None:
        if not stock_id.isdigit():
            return None
        path = f"/v1/photos/{stock_id}" if kind == "photo" else f"/v1/videos/videos/{stock_id}"
        response = await self._get(f"{self._config.base_url.rstrip('/')}{path}", accepted=(HTTP_NOT_FOUND,))
        if response.status_code == HTTP_NOT_FOUND:
            return None
        return parse_hit(self._body(response), kind, self._config.max_video_seconds)

    async def download(self, hit: StockHit, *, min_width: int) -> StockDownload:
        limit = self._config.max_image_bytes if hit.candidate.kind == "photo" else self._config.max_video_bytes
        return await download_rendition(
            self._http, hit, min_width=min_width, hosts=self._config.download_hosts, max_bytes=limit
        )
