import io

import pytest
from PIL import Image
from tests.unit.engine.media.support import ScriptedLlm, StaticPrompts, call_context, webp_frame

from motionile.engine.ai.llm.models import ImageBlock, LlmTask, LlmTimeoutError
from motionile.engine.ai.prompts.delimit import block_body
from motionile.engine.media.ports import ScreenSubject
from motionile.engine.media.screening import (
    FakeImageScreener,
    LlmImageScreener,
    ScreenUnavailableError,
    clean_screen,
    image_digest,
)
from motionile.engine.media.types import MediaSource

SUBJECT = ScreenSubject(role="illustration", source=MediaSource.GENERATED, request_id="m1")


async def test_the_screener_sends_one_small_png_and_the_pipeline_context() -> None:
    flagged = clean_screen().model_copy(update={"contains_text": True})
    llm = ScriptedLlm([flagged])
    screener = LlmImageScreener(llm, StaticPrompts())

    result = await screener.screen(webp_frame("x"), SUBJECT, call_context())

    assert result.contains_text
    call = llm.calls[0]
    assert call.task is LlmTask.VISION_REVIEW
    context_block, image_block = call.user_blocks
    assert isinstance(context_block, str)
    body = block_body(context_block, "context")
    assert body == "source: generated\nrole: illustration\nsampledFrames: 1"
    assert isinstance(image_block, ImageBlock)
    with Image.open(io.BytesIO(image_block.png)) as image:
        assert image.format == "PNG"


async def test_model_failures_and_unreadable_images_make_the_screener_unavailable() -> None:
    with pytest.raises(ScreenUnavailableError):
        await LlmImageScreener(ScriptedLlm([LlmTimeoutError()]), StaticPrompts()).screen(
            webp_frame("x"), SUBJECT, call_context()
        )
    with pytest.raises(ScreenUnavailableError):
        await LlmImageScreener(ScriptedLlm([]), StaticPrompts()).screen(b"junk", SUBJECT, call_context())


async def test_the_fake_screener_flags_scripted_images_only() -> None:
    image = webp_frame("flagged")
    flagged = clean_screen().model_copy(update={"contains_face": True})
    screener = FakeImageScreener(flagged={image_digest(image): flagged})

    assert (await screener.screen(image, SUBJECT, call_context())).contains_face
    assert (await screener.screen(webp_frame("other"), SUBJECT, call_context())) == clean_screen()
    assert len(screener.screened) == 2
