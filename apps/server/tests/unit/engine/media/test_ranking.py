from dataclasses import dataclass, field

import pytest
from tests.unit.engine.media.support import (
    JOB_ID,
    USER_ID,
    CountingAllowance,
    MemoryStore,
    ScriptedLikeness,
    ScriptedLlm,
    ScriptedSafety,
    StaticPrompts,
    call_context,
    media_request,
    verdict,
    webp_frame,
)

from motionile.engine.ai.llm.models import ImageBlock, LlmTask, LlmUnavailableError
from motionile.engine.ai.prompts.delimit import block_body
from motionile.engine.media.images.base import ImageRouter
from motionile.engine.media.ports import RankRequest
from motionile.engine.media.ranking import FakeStockRanker, LlmStockRanker, RankUnavailableError, merged_order
from motionile.engine.media.resolve import (
    Attempt,
    MediaDependencies,
    MediaJob,
    MediaResolver,
    ResolvedMedia,
    StepOutcome,
)
from motionile.engine.media.screening import FakeImageScreener
from motionile.engine.media.stock.base import StockHit
from motionile.engine.media.stock.catalog import StockCatalog
from motionile.engine.media.stock.fake import FakeStockProvider
from motionile.engine.media.types import MediaSource, StockRanking
from motionile.engine.safety.types import Decision, ImageSubject, SafetyVerdict

REQUEST = RankRequest(
    media=media_request(role="photo", aspects=("16:9", "1:1")),
    language="en",
    video_type="educational-explainer",
    promotional=False,
)
JOB = MediaJob(user_id=USER_ID, job_id=JOB_ID, scene_id="s1", scene_duration_ms=5_000, call_key="job")
POOL = 4


def thumbnails(count: int) -> list[bytes]:
    return [webp_frame(f"thumb-{index}") for index in range(count)]


async def test_one_vision_call_ranks_every_labelled_thumbnail_as_data() -> None:
    llm = ScriptedLlm([StockRanking(order=[3, 1])])

    order = await LlmStockRanker(llm, StaticPrompts()).rank(REQUEST, thumbnails(3), call_context())

    assert order == [2, 0, 1]
    assert len(llm.calls) == 1
    call = llm.calls[0]
    assert call.task is LlmTask.VISION_REVIEW
    context_block, request_block, *images = call.user_blocks
    assert isinstance(context_block, str)
    assert isinstance(request_block, str)
    assert block_body(context_block, "context") == (
        "language: en\nvideoType: educational-explainer\npromotional: false\naspects: 16:9, 1:1\ncandidates: 3"
    )
    assert block_body(request_block, "media_request") == (
        "role: photo\ndescription: a calm forest at dawn with mist between tall pine trees\n"
        "mood: calm\naltText: A misty pine forest at dawn"
    )
    assert [image.label for image in images if isinstance(image, ImageBlock)] == [
        "candidate 1 of 3",
        "candidate 2 of 3",
        "candidate 3 of 3",
    ]
    assert all(isinstance(image, ImageBlock) and image.png.startswith(b"\x89PNG") for image in images)


def test_a_ranking_keeps_known_candidates_once_and_appends_the_rest_in_order() -> None:
    assert merged_order([4, 9, 4, 0, 2], 4) == [3, 1, 0, 2]
    assert merged_order([], 3) == [0, 1, 2]


async def test_a_failed_call_makes_the_ranking_unavailable() -> None:
    llm = ScriptedLlm([LlmUnavailableError("down")])

    with pytest.raises(RankUnavailableError) as raised:
        await LlmStockRanker(llm, StaticPrompts()).rank(REQUEST, thumbnails(2), call_context())

    assert raised.value.reason == "llm_unavailable"


@pytest.mark.parametrize(
    ("images", "reason"),
    [([webp_frame("only")], "rank_candidate_count"), ([webp_frame("a"), b"not an image"], "rank_image_unreadable")],
)
async def test_unrankable_candidates_never_reach_the_model(images: list[bytes], reason: str) -> None:
    llm = ScriptedLlm([])

    with pytest.raises(RankUnavailableError) as raised:
        await LlmStockRanker(llm, StaticPrompts()).rank(REQUEST, images, call_context())

    assert raised.value.reason == reason
    assert llm.calls == []


@dataclass
class SecondImageBlocked(ScriptedSafety):
    seen: int = 0

    async def check_image(self, subject: ImageSubject, data: bytes, media_type: str) -> SafetyVerdict:
        del data, media_type
        self.images.append(subject)
        self.seen += 1
        return verdict(Decision.BLOCK, "moderation_sexual") if self.seen == 2 else verdict(Decision.ALLOW)


@dataclass
class ThumbnailsBlockedThenEverything(ScriptedSafety):
    blocked_views: frozenset[int] = frozenset({2, 3})
    seen: int = 0

    async def check_image(self, subject: ImageSubject, data: bytes, media_type: str) -> SafetyVerdict:
        del data, media_type
        self.images.append(subject)
        self.seen += 1
        allowed = self.seen <= POOL and self.seen not in self.blocked_views
        return verdict(Decision.ALLOW) if allowed else verdict(Decision.BLOCK, "moderation_sexual")


class RecordingResolver(MediaResolver):
    def __init__(self, dependencies: MediaDependencies) -> None:
        super().__init__(dependencies)
        self.used: list[str] = []

    async def _use_hit(self, attempt: Attempt, hit: StockHit, min_width: int) -> StepOutcome:
        self.used.append(hit.candidate.stock_id)
        return await super()._use_hit(attempt, hit, min_width)


@dataclass
class RankHarness:
    ranker: FakeStockRanker
    stock: FakeStockProvider = field(default_factory=FakeStockProvider)
    safety: ScriptedSafety = field(default_factory=ScriptedSafety)
    store: MemoryStore = field(default_factory=MemoryStore)

    def dependencies(self) -> MediaDependencies:
        return MediaDependencies(
            safety=self.safety,
            likeness=ScriptedLikeness(),
            screener=FakeImageScreener(),
            store=self.store,
            allowance=CountingAllowance(),
            images=ImageRouter([]),
            stock=StockCatalog([self.stock]),
            ranker=self.ranker,
        )

    def resolver(self) -> MediaResolver:
        return MediaResolver(self.dependencies())

    def recording_resolver(self) -> RecordingResolver:
        return RecordingResolver(self.dependencies())


async def test_the_resolver_tries_the_best_ranked_stock_photo_first() -> None:
    harness = RankHarness(FakeStockRanker(order=(2, 0)))

    outcome = await harness.resolver().resolve(media_request(role="photo"), JOB)

    assert isinstance(outcome, ResolvedMedia)
    assert outcome.source is MediaSource.STOCK
    assert harness.ranker.ranked == [POOL]
    pool = harness.stock.downloads[:POOL]
    assert harness.stock.downloads[POOL] == pool[2]


async def test_an_unavailable_ranking_keeps_the_provider_order() -> None:
    harness = RankHarness(FakeStockRanker(order=(3,), unavailable=True))

    outcome = await harness.resolver().resolve(media_request(role="photo"), JOB)

    assert isinstance(outcome, ResolvedMedia)
    assert harness.ranker.ranked == [POOL]
    assert harness.stock.downloads[POOL] == harness.stock.downloads[0]


async def test_a_blocked_thumbnail_is_never_shown_to_the_ranker_and_goes_last() -> None:
    harness = RankHarness(FakeStockRanker(order=(0, 1, 2)), safety=SecondImageBlocked())

    outcome = await harness.resolver().resolve(media_request(role="photo"), JOB)

    assert isinstance(outcome, ResolvedMedia)
    assert harness.ranker.ranked == [POOL - 1]
    blocked = harness.stock.downloads[1]
    assert harness.stock.downloads[POOL] == harness.stock.downloads[0]
    assert harness.stock.downloads[POOL] != blocked


async def test_a_blocked_thumbnail_never_reaches_use_hit_even_when_every_other_candidate_fails() -> None:
    harness = RankHarness(FakeStockRanker(order=(0, 1)), safety=ThumbnailsBlockedThenEverything())
    resolver = harness.recording_resolver()

    outcome = await resolver.resolve(media_request(role="photo"), JOB)

    assert not isinstance(outcome, ResolvedMedia)
    viewed = harness.stock.downloads[:POOL]
    blocked = {viewed[1], viewed[2]}
    assert harness.ranker.ranked == [POOL - len(blocked)]
    assert len(resolver.used) == 3
    assert resolver.used[:2] == [viewed[0], viewed[3]]
    assert blocked.isdisjoint(resolver.used)
    assert blocked.isdisjoint(harness.stock.downloads[POOL:])


async def test_a_single_candidate_is_used_without_a_ranking_call() -> None:
    harness = RankHarness(FakeStockRanker(), stock=FakeStockProvider(hits_per_query=1))

    outcome = await harness.resolver().resolve(media_request(role="photo"), JOB)

    assert isinstance(outcome, ResolvedMedia)
    assert harness.ranker.ranked == []
    assert len(harness.stock.downloads) == 1
