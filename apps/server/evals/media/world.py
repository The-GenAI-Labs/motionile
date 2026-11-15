from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final
from uuid import UUID

from evals.media_datasets import MediaCase
from evals.media_fixtures import FIXTURE_SIZE, FixtureName, fixture_image
from evals.world import stable_id
from motionile.engine.ai.llm.images import GeneratedImage, ImageRequest, ImageUnavailableError
from motionile.engine.ai.llm.models import CallContext
from motionile.engine.ai.llm.outputs import MediaQueryPlan
from motionile.engine.ai.storyboard_v3 import StockId, StockProviderName
from motionile.engine.media.ports import MediaItem, QueryRequest, RankRequest, StockRanker, StoredMedia
from motionile.engine.media.queries import LlmQueryWriter
from motionile.engine.media.stock.base import StockDownload, StockHit, StockPage, StockQuery
from motionile.engine.media.stock.fake import fake_hit
from motionile.engine.media.types import SceneAssetRef, StockKind
from motionile.engine.safety.types import Decision, ImageSubject, SafetyVerdict, TextSubject

PROVIDER: Final = "eval"
MODEL: Final = "eval-image-1"
STOCK_PROVIDER: Final[StockProviderName] = "pixabay"
STOCK_ID_BASE: Final = 7_100_000
PNG_MEDIA_TYPE: Final = "image/png"


class AllowingSafety:
    def __init__(self) -> None:
        self.texts: list[TextSubject] = []
        self.images: list[ImageSubject] = []

    async def check_text(self, subject: TextSubject) -> SafetyVerdict:
        self.texts.append(subject)
        return SafetyVerdict(Decision.ALLOW, None, None)

    async def check_image(self, subject: ImageSubject, data: bytes, media_type: str) -> SafetyVerdict:
        del data, media_type
        self.images.append(subject)
        return SafetyVerdict(Decision.ALLOW, None, None)


class FixtureImageGenerator:
    def __init__(self, fixtures: Sequence[FixtureName]) -> None:
        self._fixtures = list(fixtures)
        self.prompts: list[str] = []

    @property
    def name(self) -> str:
        return PROVIDER

    @property
    def model(self) -> str:
        return MODEL

    async def generate(self, request: ImageRequest, context: CallContext) -> GeneratedImage:
        del context
        self.prompts.append(request.prompt)
        if len(self.prompts) > len(self._fixtures):
            raise ImageUnavailableError("no eval fixture left")
        width, height = FIXTURE_SIZE
        return GeneratedImage(
            data=fixture_image(self._fixtures[len(self.prompts) - 1]),
            media_type=PNG_MEDIA_TYPE,
            width=width,
            height=height,
            provider=PROVIDER,
            model=MODEL,
            cost_micros_usd=0,
            has_c2pa=False,
            attempts=1,
        )


class FixtureStockProvider:
    def __init__(self, fixtures: Sequence[FixtureName]) -> None:
        self._fixtures = {str(STOCK_ID_BASE + index): name for index, name in enumerate(fixtures)}
        self.queries: list[StockQuery] = []
        self.downloads: list[str] = []

    @property
    def name(self) -> StockProviderName:
        return STOCK_PROVIDER

    async def search(self, query: StockQuery) -> StockPage:
        self.queries.append(query)
        if query.kind == "video":
            return StockPage(provider=STOCK_PROVIDER, hits=[])
        hits = [fake_hit(STOCK_PROVIDER, "photo", stock_id, query.text) for stock_id in self._fixtures]
        return StockPage(provider=STOCK_PROVIDER, hits=hits)

    async def lookup(self, kind: StockKind, stock_id: StockId) -> StockHit | None:
        if kind == "video" or stock_id not in self._fixtures:
            return None
        return fake_hit(STOCK_PROVIDER, kind, stock_id, "")

    async def download(self, hit: StockHit, *, min_width: int) -> StockDownload:
        del min_width
        stock_id = hit.candidate.stock_id
        self.downloads.append(stock_id)
        width, height = FIXTURE_SIZE
        return StockDownload(data=fixture_image(self._fixtures[stock_id]), width=width, height=height, fps=None)


class RecordingStore:
    def __init__(self, case_id: str) -> None:
        self._case_id = case_id
        self.items: list[MediaItem] = []

    async def save(self, item: MediaItem) -> SceneAssetRef:
        self.items.append(item)
        number = len(self.items)
        return SceneAssetRef(
            asset_id=stable_id("media", self._case_id, "asset", str(number)),
            kind="sequence" if item.is_sequence else "image",
            role=item.role,
            alt_text=item.alt_text,
            variants={
                aspect: stable_id("media", self._case_id, "variant", f"{number}:{aspect}") for aspect in item.stills
            },
        )

    async def existing(self, user_id: UUID, asset_id: UUID) -> StoredMedia | None:
        del user_id, asset_id
        return None


@dataclass
class CountingAllowance:
    taken: int = 0

    async def take(self, user_id: UUID, job_id: UUID | None) -> bool:
        del user_id, job_id
        self.taken += 1
        return True


@dataclass
class RecordingQueryWriter:
    writer: LlmQueryWriter
    plans: list[MediaQueryPlan] = field(default_factory=list[MediaQueryPlan])

    async def plan(self, request: QueryRequest, context: CallContext) -> MediaQueryPlan:
        written = await self.writer.plan(request, context)
        self.plans.append(written)
        return written


@dataclass(frozen=True, slots=True)
class Ranking:
    thumbnails: tuple[bytes, ...]
    order: tuple[int, ...]

    @property
    def best(self) -> bytes:
        return self.thumbnails[self.order[0]]


@dataclass
class RecordingRanker:
    ranker: StockRanker
    rankings: list[Ranking]

    async def rank(self, request: RankRequest, thumbnails: Sequence[bytes], context: CallContext) -> list[int]:
        order = await self.ranker.rank(request, thumbnails, context)
        self.rankings.append(Ranking(tuple(thumbnails), tuple(order)))
        return order


@dataclass(frozen=True, slots=True)
class MediaWorld:
    safety: AllowingSafety
    generator: FixtureImageGenerator
    stock: FixtureStockProvider
    store: RecordingStore
    allowance: CountingAllowance
    rankings: list[Ranking] = field(default_factory=list[Ranking])


def world_for(case: MediaCase) -> MediaWorld:
    return MediaWorld(
        safety=AllowingSafety(),
        generator=FixtureImageGenerator(case.generated),
        stock=FixtureStockProvider(case.stock),
        store=RecordingStore(case.id),
        allowance=CountingAllowance(),
    )
