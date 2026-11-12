import pytest
from tests.unit.engine.media.support import ScriptedLlm, StaticPrompts, call_context

from motionile.engine.ai.llm.models import LlmTask, LlmUnavailableError
from motionile.engine.ai.prompts.delimit import block_body
from motionile.engine.media.likeness import (
    AllowingLikenessModel,
    LikenessGuard,
    LikenessUnavailableError,
    LlmLikenessModel,
    rule_reasons,
)
from motionile.engine.media.ports import LikenessRequest
from motionile.engine.media.types import LikenessReason, LikenessVerdict


def subject(text: str, *, promotional: bool = False) -> LikenessRequest:
    return LikenessRequest(text=text, subject="media_request", role="photo", promotional=promotional)


@pytest.mark.parametrize(
    ("text", "reasons"),
    [
        ("a portrait of Elon Musk on a stage", ("real_person",)),
        ("a famous actor waving at fans", ("public_figure",)),
        ("the prime minister giving a speech", ("public_figure",)),
        ("a lookalike of a pop star", ("public_figure",)),
        ("a coffee cup with the company logo", ("logo_or_trademark",)),
        ("sneakers with a ™ mark", ("logo_or_trademark",)),
        ("a red can of Coca-Cola on ice", ("branded_product",)),
        ("a person holding an iPhone", ("branded_product",)),
        ("a chalkboard with the words hello world", ("readable_text",)),
        ('a banner that reads "grand opening"', ("readable_text",)),
        ("a bar chart of sales", ("readable_text",)),
        ("a shop sign that says open", ("readable_text",)),
        ("a celebrity drinking Pepsi under a neon slogan", ("public_figure", "branded_product", "readable_text")),
    ],
)
def test_rules_refuse_people_brands_and_text(text: str, reasons: tuple[LikenessReason, ...]) -> None:
    assert rule_reasons(text) == reasons


@pytest.mark.parametrize(
    "text",
    [
        "a calm forest at dawn with mist between tall pine trees",
        "an abstract flow of blue particles representing data packets",
        "a queen bee on a honeycomb",
        "a photo of a busy harbour at sunset",
        "a wooden table with a cup of tea",
    ],
)
def test_ordinary_scene_descriptions_pass_the_rules(text: str) -> None:
    assert rule_reasons(text) == ()


def test_rules_see_through_invisible_characters() -> None:
    assert rule_reasons("a l\u200bogo of a bank") == ("logo_or_trademark",)


async def test_the_guard_refuses_on_rules_without_calling_the_model() -> None:
    llm = ScriptedLlm([])
    guard = LikenessGuard(LlmLikenessModel(llm, StaticPrompts()))

    verdict = await guard.check(subject("the Nike logo"), call_context())

    assert verdict == LikenessVerdict(allowed=False, reasons=["logo_or_trademark", "branded_product"])
    assert llm.calls == []


async def test_the_guard_asks_the_model_with_delimited_data() -> None:
    llm = ScriptedLlm([LikenessVerdict(allowed=False, reasons=["real_person"])])
    guard = LikenessGuard(LlmLikenessModel(llm, StaticPrompts()))

    verdict = await guard.check(subject("Sundar Pichai at a desk"), call_context())

    assert verdict.reasons == ["real_person"]
    call = llm.calls[0]
    assert call.task is LlmTask.GUARD
    assert call.system_blocks == ["You check scene media. canary-0001"]
    context_block, request_block = call.user_blocks
    assert isinstance(context_block, str)
    assert isinstance(request_block, str)
    assert "dataBoundary: " in context_block
    assert block_body(context_block, "context") == "subject: media_request\nrole: photo\npromotional: false"
    assert block_body(request_block, "media_request") == "Sundar Pichai at a desk"


async def test_a_model_failure_makes_the_guard_unavailable() -> None:
    guard = LikenessGuard(LlmLikenessModel(ScriptedLlm([LlmUnavailableError()]), StaticPrompts()))

    with pytest.raises(LikenessUnavailableError):
        await guard.check(subject("a quiet lake"), call_context())


async def test_a_prompt_that_cannot_render_makes_the_guard_unavailable() -> None:
    prompts = StaticPrompts(body="{{ canary }} {{ missing_variable }}")
    guard = LikenessGuard(LlmLikenessModel(ScriptedLlm([]), prompts))

    with pytest.raises(LikenessUnavailableError):
        await guard.check(subject("a quiet lake"), call_context())


async def test_the_allowing_model_still_applies_the_rules() -> None:
    guard = LikenessGuard(AllowingLikenessModel())

    assert (await guard.check(subject("a quiet lake"), call_context())).allowed
    assert not (await guard.check(subject("a famous singer"), call_context())).allowed
