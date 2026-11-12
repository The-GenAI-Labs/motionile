import re
import unicodedata
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Annotated, Final, Literal, Protocol

from pydantic import Field, StringConstraints

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.storyboard_v3 import StockId, StockProviderName
from motionile.engine.media.transport import MediaHttp, MediaHttpError, host_matches
from motionile.engine.media.types import HttpsUrl, StockCandidate, StockKind

type StockOrientation = Literal["landscape", "portrait", "square"]
type HitDescription = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]

MAX_QUERY_CHARACTERS: Final = 100
MAX_PAGE: Final = 20
MIN_PER_PAGE: Final = 3
MAX_PER_PAGE: Final = 80
MAX_RENDITIONS: Final = 16
MAX_HITS: Final = 80
DEFAULT_TARGET_FPS: Final = 30.0
WHITESPACE: Final = re.compile(r"\s+")

PEXELS_LICENSE_NAME: Final = "Pexels License (Terms 2026-10-20)"
PEXELS_LICENSE_URL: Final = "https://www.pexels.com/license/"
PIXABAY_LICENSE_NAME: Final = "Pixabay Content License (Terms 2026-10-20)"
PIXABAY_LICENSE_URL: Final = "https://pixabay.com/service/license-summary/"
ACCEPTED_LICENSES: Final[Mapping[StockProviderName, tuple[str, str]]] = {
    "pexels": (PEXELS_LICENSE_NAME, PEXELS_LICENSE_URL),
    "pixabay": (PIXABAY_LICENSE_NAME, PIXABAY_LICENSE_URL),
}
PROVIDER_LABELS: Final[Mapping[StockProviderName, tuple[str, str]]] = {
    "pexels": ("on Pexels", "Photo"),
    "pixabay": ("from Pixabay", "Image"),
}


@dataclass(frozen=True, slots=True)
class AttributionLink:
    provider: StockProviderName
    text: str
    url: str


ATTRIBUTION_LINKS: Final[Mapping[StockProviderName, AttributionLink]] = {
    "pixabay": AttributionLink("pixabay", "Images and videos from Pixabay", "https://pixabay.com/"),
    "pexels": AttributionLink("pexels", "Photos provided by Pexels", "https://www.pexels.com"),
}


class StockErrorCode:
    UNAVAILABLE: Final = "stock_unavailable"
    RATE_LIMITED: Final = "stock_rate_limited"
    INVALID_QUERY: Final = "stock_query_invalid"
    DOWNLOAD_REFUSED: Final = "stock_download_refused"


class StockError(Exception):
    code: str = StockErrorCode.UNAVAILABLE

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code)


class StockUnavailableError(StockError):
    code = StockErrorCode.UNAVAILABLE


class StockRateLimitedError(StockError):
    code = StockErrorCode.RATE_LIMITED

    def __init__(self, retry_after_seconds: float | None = None) -> None:
        super().__init__()
        self.retry_after_seconds = retry_after_seconds


class StockQueryInvalidError(StockError):
    code = StockErrorCode.INVALID_QUERY


class StockDownloadRefusedError(StockError):
    code = StockErrorCode.DOWNLOAD_REFUSED


def normalize_query(text: str) -> str:
    spaced = WHITESPACE.sub(" ", unicodedata.normalize("NFKC", text))
    printable = "".join(character for character in spaced if unicodedata.category(character)[0] != "C")
    return WHITESPACE.sub(" ", printable).strip().lower()[:MAX_QUERY_CHARACTERS].strip()


@dataclass(frozen=True, slots=True)
class StockQuery:
    text: str
    kind: StockKind
    orientation: StockOrientation
    min_width: int = 1
    min_height: int = 1
    page: int = 1
    per_page: int = 20

    def __post_init__(self) -> None:
        normalized = normalize_query(self.text)
        if not normalized:
            raise StockQueryInvalidError("a stock query needs words to search for")
        object.__setattr__(self, "text", normalized)
        if not 1 <= self.page <= MAX_PAGE or not MIN_PER_PAGE <= self.per_page <= MAX_PER_PAGE:
            raise StockQueryInvalidError("the stock page is out of range")
        if self.min_width < 1 or self.min_height < 1:
            raise StockQueryInvalidError("the minimum size must be positive")


class StockRendition(AiModel):
    url: HttpsUrl
    width: Annotated[int, Field(ge=1, le=20_000)]
    height: Annotated[int, Field(ge=1, le=20_000)]
    fps: Annotated[float, Field(gt=0, le=240)] | None = None


class StockHit(AiModel):
    candidate: StockCandidate
    renditions: Annotated[list[StockRendition], Field(min_length=1, max_length=MAX_RENDITIONS)]
    description: HitDescription = ""


class StockPage(AiModel):
    provider: StockProviderName
    hits: Annotated[list[StockHit], Field(max_length=MAX_HITS)] = Field(default_factory=list[StockHit])


@dataclass(frozen=True, slots=True)
class StockDownload:
    data: bytes = field(repr=False)
    width: int
    height: int
    fps: float | None


class StockProvider(Protocol):
    @property
    def name(self) -> StockProviderName: ...

    async def search(self, query: StockQuery) -> StockPage: ...

    async def lookup(self, kind: StockKind, stock_id: StockId) -> StockHit | None: ...

    async def download(self, hit: StockHit, *, min_width: int) -> StockDownload: ...


def license_accepted(candidate: StockCandidate) -> bool:
    accepted = ACCEPTED_LICENSES.get(candidate.provider)
    return accepted == (candidate.license_name, candidate.license_url)


def attribution_text(candidate: StockCandidate) -> str:
    place, still_word = PROVIDER_LABELS[candidate.provider]
    noun = "Video" if candidate.kind == "video" else still_word
    return f"{noun} by {candidate.author_name} {place}"


def fps_distance(rendition: StockRendition, target_fps: float) -> float:
    return abs((rendition.fps or target_fps) - target_fps)


def choose_rendition(hit: StockHit, *, min_width: int, target_fps: float = DEFAULT_TARGET_FPS) -> StockRendition:
    wide_enough = [rendition for rendition in hit.renditions if rendition.width >= min_width]
    if wide_enough:
        return min(wide_enough, key=lambda rendition: (rendition.width, fps_distance(rendition, target_fps)))
    return max(hit.renditions, key=lambda rendition: (rendition.width, -fps_distance(rendition, target_fps)))


def stock_error(error: MediaHttpError) -> StockError:
    if error.rate_limited:
        return StockRateLimitedError(error.retry_after_seconds)
    return StockUnavailableError(error.reason)


async def download_rendition(
    http: MediaHttp,
    hit: StockHit,
    *,
    min_width: int,
    hosts: Collection[str],
    max_bytes: int,
) -> StockDownload:
    rendition = choose_rendition(hit, min_width=min_width)
    if not host_matches(rendition.url, hosts):
        raise StockDownloadRefusedError("the stock file is not on an allowed host")
    try:
        response = await http.request("GET", rendition.url, headers={"Accept": "*/*"}, max_bytes=max_bytes)
    except MediaHttpError as error:
        raise stock_error(error) from None
    if not response.content:
        raise StockUnavailableError("the stock file is empty")
    return StockDownload(data=response.content, width=rendition.width, height=rendition.height, fps=rendition.fps)
