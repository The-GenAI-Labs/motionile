from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from motionile.engine.ai.llm.models import CallContext, ImageBlock, LlmCall, LlmClient, LlmError, LlmTask
from motionile.engine.ai.ports import PromptStore
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.prompts.render import PromptRenderError, render_active
from motionile.engine.ai.storyboard_v3 import MediaRequest
from motionile.engine.media.policy import MAX_MOOD_CHARACTERS, clean_text, scene_description
from motionile.engine.media.ports import RankRequest
from motionile.engine.media.types import MAX_RANKED_CANDIDATES, StockRanking
from motionile.engine.media.variants import UnsupportedImageError, screening_png_async

RANK_PROMPT_KEY: Final = "media.rank"
MIN_RANKED: Final = 2
MAX_RANKED: Final = MAX_RANKED_CANDIDATES


class RankUnavailableError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def rank_context(request: RankRequest, count: int) -> str:
    return "\n".join(
        [
            f"language: {request.language}",
            f"videoType: {request.video_type}",
            f"promotional: {'true' if request.promotional else 'false'}",
            f"aspects: {', '.join(request.media.aspects)}",
            f"candidates: {count}",
        ]
    )


def rank_request_text(media: MediaRequest) -> str:
    lines = [f"role: {media.role}", f"description: {scene_description(media)}"]
    if media.mood is not None:
        lines.append(f"mood: {clean_text(media.mood, MAX_MOOD_CHARACTERS)}")
    lines.append(f"altText: {media.alt_text}")
    return "\n".join(lines)


def thumbnail_label(index: int, count: int) -> str:
    return f"candidate {index + 1} of {count}"


def merged_order(ranking: Sequence[int], count: int) -> list[int]:
    order: list[int] = []
    for number in ranking:
        index = number - 1
        if 0 <= index < count and index not in order:
            order.append(index)
    order.extend(index for index in range(count) if index not in order)
    return order


class LlmStockRanker:
    def __init__(
        self,
        llm: LlmClient,
        prompts: PromptStore,
        *,
        task: LlmTask = LlmTask.VISION_REVIEW,
        prompt_key: str = RANK_PROMPT_KEY,
    ) -> None:
        self._llm = llm
        self._prompts = prompts
        self._task = task
        self._prompt_key = prompt_key

    async def rank(self, request: RankRequest, thumbnails: Sequence[bytes], context: CallContext) -> list[int]:
        count = len(thumbnails)
        if not MIN_RANKED <= count <= MAX_RANKED:
            raise RankUnavailableError("rank_candidate_count")
        try:
            pngs = [await screening_png_async(thumbnail) for thumbnail in thumbnails]
        except UnsupportedImageError:
            raise RankUnavailableError("rank_image_unreadable") from None
        try:
            system = render_active(await self._prompts.active(self._prompt_key))
        except PromptRenderError:
            raise RankUnavailableError("rank_prompt_unavailable") from None
        boundary = DataBoundary.new()
        call = LlmCall(
            task=self._task,
            context=context,
            system_blocks=[system],
            user_blocks=[
                delimit("context", rank_context(request, count), boundary=boundary),
                delimit("media_request", rank_request_text(request.media), boundary=boundary),
                *(ImageBlock(png=png, label=thumbnail_label(index, count)) for index, png in enumerate(pngs)),
            ],
        )
        try:
            ranking = (await self._llm.generate(call, StockRanking)).output
        except LlmError as error:
            raise RankUnavailableError(error.code.value) from None
        return merged_order(ranking.order, count)


@dataclass
class FakeStockRanker:
    order: tuple[int, ...] = ()
    unavailable: bool = False
    ranked: list[int] = field(default_factory=list[int])

    async def rank(self, request: RankRequest, thumbnails: Sequence[bytes], context: CallContext) -> list[int]:
        del request, context
        self.ranked.append(len(thumbnails))
        if self.unavailable:
            raise RankUnavailableError("fake_unavailable")
        return merged_order([index + 1 for index in self.order], len(thumbnails))
