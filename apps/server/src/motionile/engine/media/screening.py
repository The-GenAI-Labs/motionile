import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from motionile.engine.ai.llm.models import CallContext, ImageBlock, LlmCall, LlmClient, LlmError, LlmTask
from motionile.engine.ai.ports import PromptStore
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.prompts.render import PromptRenderError, render_active
from motionile.engine.media.ports import ScreenSubject
from motionile.engine.media.types import ScreenResult
from motionile.engine.media.variants import UnsupportedImageError, screening_png_async

SCREEN_PROMPT_KEY: Final = "media.screen"
SCREEN_IMAGE_LABEL: Final = "image 1 of 1"
CLEAN_CONFIDENCE: Final = 0.99


class ScreenUnavailableError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def clean_screen() -> ScreenResult:
    return ScreenResult(
        contains_text=False,
        contains_person=False,
        contains_face=False,
        contains_logo_or_brand=False,
        contains_minor=False,
        nsfw=False,
        violence=False,
        self_harm=False,
        confidence=CLEAN_CONFIDENCE,
    )


def screen_context(subject: ScreenSubject) -> str:
    return f"source: {subject.source.value}\nrole: {subject.role}\nsampledFrames: {subject.sampled_frames}"


class LlmImageScreener:
    def __init__(
        self,
        llm: LlmClient,
        prompts: PromptStore,
        *,
        task: LlmTask = LlmTask.VISION_REVIEW,
        prompt_key: str = SCREEN_PROMPT_KEY,
    ) -> None:
        self._llm = llm
        self._prompts = prompts
        self._task = task
        self._prompt_key = prompt_key

    async def screen(self, image: bytes, subject: ScreenSubject, context: CallContext) -> ScreenResult:
        try:
            png = await screening_png_async(image)
        except UnsupportedImageError:
            raise ScreenUnavailableError("screen_image_unreadable") from None
        try:
            system = render_active(await self._prompts.active(self._prompt_key))
        except PromptRenderError:
            raise ScreenUnavailableError("screen_prompt_unavailable") from None
        boundary = DataBoundary.new()
        call = LlmCall(
            task=self._task,
            context=context,
            system_blocks=[system],
            user_blocks=[
                delimit("context", screen_context(subject), boundary=boundary),
                ImageBlock(png=png, label=SCREEN_IMAGE_LABEL),
            ],
        )
        try:
            return (await self._llm.generate(call, ScreenResult)).output
        except LlmError as error:
            raise ScreenUnavailableError(error.code.value) from None


def image_digest(image: bytes) -> str:
    return hashlib.sha256(image).hexdigest()


@dataclass
class FakeImageScreener:
    flagged: Mapping[str, ScreenResult] = field(default_factory=dict[str, ScreenResult])
    unavailable: bool = False
    screened: list[ScreenSubject] = field(default_factory=list[ScreenSubject])

    async def screen(self, image: bytes, subject: ScreenSubject, context: CallContext) -> ScreenResult:
        del context
        self.screened.append(subject)
        if self.unavailable:
            raise ScreenUnavailableError("fake_unavailable")
        return self.flagged.get(image_digest(image), clean_screen())
