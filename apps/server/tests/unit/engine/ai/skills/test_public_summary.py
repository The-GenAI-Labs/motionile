from dataclasses import dataclass, field

import pytest
from pydantic import BaseModel

from motionile.core.ids import new_id
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmResult, LlmUsage
from motionile.engine.ai.ports import ActivePrompt
from motionile.engine.ai.prompts.canary import new_canary
from motionile.engine.ai.prompts.delimit import DataBoundary
from motionile.engine.ai.skills.summary import (
    RETRY_NOTE,
    SUMMARY_PROMPT_KEY,
    SkillSummarizer,
    SummaryRejectedError,
    SummarySource,
    summary_blocks,
)

BODY = (
    "Always open every scene with a single bold heading in the accent colour and keep at most three lines of text "
    "under it so the narration stays ahead of the reader. Use the token --accent for highlights only."
)
CLEAN = (
    "A visual skill for calm, readable explainer scenes. It favours short headings, generous spacing and a "
    "restrained palette so the narration carries the explanation."
)
COPIED = "Intro. Always open every scene with a single bold heading in the accent colour and keep at most three lines."
SOURCE = SummarySource("minimal-dark", "Minimal dark", "A calm dark look", BODY)
CONTEXT = CallContext(user_id=new_id(), job_id=None, stage="seed", call_key="seed")


@dataclass
class ScriptedModel:
    answers: list[str]
    calls: list[LlmCall] = field(default_factory=list[LlmCall])

    async def generate[OutputT: BaseModel](self, call: LlmCall, output: type[OutputT]) -> LlmResult[OutputT]:
        self.calls.append(call)
        text = self.answers.pop(0)
        usage = LlmUsage("fake", "fake/route", 1, 1, 0, 0)
        return LlmResult(
            output=output.model_validate({"summaryMd": text}), usage=usage, attempts=1, fallback_used=False
        )


@dataclass
class Prompts:
    canary: str = field(default_factory=new_canary)

    async def active(self, key: str) -> ActivePrompt:
        assert key == SUMMARY_PROMPT_KEY
        return ActivePrompt(
            key=key,
            version_id=new_id(),
            version=1,
            body="Summarize the skill without quoting it. Marker {{ canary }}.",
            canary=self.canary,
            variables=("canary",),
        )


async def test_a_summary_in_its_own_words_is_accepted() -> None:
    model = ScriptedModel([CLEAN])

    summary = await SkillSummarizer(model, Prompts()).summarize(SOURCE, CONTEXT)

    assert summary == CLEAN
    (call,) = model.calls
    assert any("<reference_document" in str(block) for block in call.user_blocks)


async def test_a_summary_that_copies_the_skill_is_retried_with_a_note() -> None:
    model = ScriptedModel([COPIED, CLEAN])

    summary = await SkillSummarizer(model, Prompts()).summarize(SOURCE, CONTEXT)

    assert summary == CLEAN
    assert len(model.calls) == 2
    assert any("rejected" in str(block) for block in model.calls[1].user_blocks)


async def test_code_markup_and_canary_leaks_are_rejected_until_attempts_run_out() -> None:
    prompts = Prompts()
    model = ScriptedModel(
        [
            "Use this:\n```css\n.a { color: red }\n```\nand that is the whole skill really, nothing else.",
            f"A calm look that is easy to read for everyone, marker {prompts.canary} included here.",
            "Too short",
        ]
    )

    with pytest.raises(SummaryRejectedError):
        await SkillSummarizer(model, prompts).summarize(SOURCE, CONTEXT)

    assert len(model.calls) == 3


@pytest.mark.parametrize("retry", [False, True])
def test_the_retry_note_lives_inside_the_single_context_block(retry: bool) -> None:
    boundary = DataBoundary.new()

    blocks = summary_blocks(SOURCE, retry, boundary)

    contexts = [block for block in blocks if block.startswith("<context")]
    (context,) = contexts
    assert len(blocks) == 2
    assert boundary.announcement in context
    assert (RETRY_NOTE in context) is retry
    assert all(RETRY_NOTE not in block for block in blocks if block is not context)
