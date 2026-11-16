from collections.abc import Mapping

import pytest
from tests.fakes.llm import InMemoryUsageLedger
from tests.unit.engine.ai.llm.support import (
    ANTHROPIC_MODEL,
    FIXTURES_ROOT,
    Answer,
    RecordingSpan,
    RecordingTracer,
    ScriptedCompletions,
    Sleeps,
    client_config,
    completion,
    half_jitter,
    make_call,
    routing_for,
    valid_answer,
)

from motionile.engine.ai.guardrails.decision import GuardDecision
from motionile.engine.ai.llm.config import StaticBudget, StaticRouting
from motionile.engine.ai.llm.fake import FakeLlm
from motionile.engine.ai.llm.litellm_client import LiteLlmClient
from motionile.engine.ai.llm.litellm_gateway import litellm
from motionile.engine.ai.llm.metadata import CallMetadataKey
from motionile.engine.ai.llm.models import CallContext, ImageBlock, LlmCall, LlmTask
from motionile.engine.ai.llm.trace_policy import (
    PRIVATE_TAGS,
    WITHHELD_STAGES,
    WITHHELD_VALUE,
    block_summary,
    trace_input,
    trace_output,
)
from motionile.engine.ai.prompts.delimit import DATA_TAGS, DataBoundary, delimit

BOUNDARY = DataBoundary("Tz8_k3-Hn5QwE1rYu7oIp2")


def data_block(tag: str, text: str, attributes: Mapping[str, str] | None = None) -> str:
    return delimit(tag, text, boundary=BOUNDARY, attributes=attributes)


PRIVATE_MEMORY = "I live at 12 Orchard Lane and my dentist is Dr. Rao"
PRIVATE_PASSAGE = "Quarterly revenue of the confidential Atlas programme was 41 crore"
PRIVATE_SKILL = "Always open with the house style phrase of the studio"
PRIVATE_COMMENT = "The narrator mispronounced my daughter's name Anaya"
PRIVATE_OUTPUT = "remembered dentist Dr. Rao"


def contextual(stage: str) -> CallContext:
    base = make_call().context
    return CallContext(user_id=base.user_id, job_id=base.job_id, stage=stage, call_key=base.call_key)


def call_with(*blocks: object, stage: str = "plan", metadata: Mapping[str, str] | None = None) -> LlmCall:
    user = tuple(block for block in blocks if isinstance(block, str | ImageBlock))
    return make_call(user=user, call_context=contextual(stage), metadata=metadata)


def test_a_memory_block_is_traced_by_tag_and_length_only() -> None:
    block = data_block("user_memory", f"- preference: {PRIVATE_MEMORY}")

    summary = block_summary(block)

    assert summary == f"<user_memory>[{len(PRIVATE_MEMORY) + len('- preference: ')} characters withheld]</user_memory>"
    assert PRIVATE_MEMORY not in summary


def test_a_document_block_keeps_its_id_and_loses_the_title_heading_and_text() -> None:
    block = data_block(
        "reference_document",
        PRIVATE_PASSAGE,
        attributes={"id": "chunk-7", "source": "Atlas board pack", "heading": "Revenue", "flagged": "true"},
    )

    summary = block_summary(block)

    expected_length = len(PRIVATE_PASSAGE)
    assert summary == (
        f'<reference_document id="chunk-7" flagged="true">[{expected_length} characters withheld]</reference_document>'
    )
    assert "Atlas" not in summary
    assert "Revenue" not in summary


def test_a_skill_block_keeps_only_the_skill_name() -> None:
    summary = block_summary(data_block("user_skill", PRIVATE_SKILL, attributes={"name": "house-style"}))

    assert summary == f'<user_skill name="house-style">[{len(PRIVATE_SKILL)} characters withheld]</user_skill>'


@pytest.mark.parametrize("tag", sorted(PRIVATE_TAGS))
def test_every_private_tag_hides_its_text(tag: str) -> None:
    summary = block_summary(data_block(tag, PRIVATE_COMMENT))

    assert PRIVATE_COMMENT not in summary
    assert summary.startswith(f"<{tag}>[")


def test_private_tags_are_all_known_data_tags() -> None:
    required = {"user_memory", "reference_document", "user_skill", "feedback_comment"}

    assert set(DATA_TAGS).issuperset(PRIVATE_TAGS)
    assert PRIVATE_TAGS.issuperset(required)


def test_a_query_block_images_and_plain_text_are_traced_as_before() -> None:
    query = data_block("user_query", "How do tides work?")

    assert block_summary(query) == query
    assert block_summary("plain text") == "plain text"
    assert block_summary(ImageBlock(png=b"x", label="frame")) == "[image: frame]"


def test_trace_input_joins_summaries_and_still_redacts_secrets() -> None:
    call = call_with(
        data_block("user_query", "mail me at person@example.com"), data_block("user_memory", PRIVATE_MEMORY)
    )

    text = trace_input(call)

    assert "person@example.com" not in text
    assert PRIVATE_MEMORY not in text
    assert "characters withheld" in text


@pytest.mark.parametrize("stage", sorted(WITHHELD_STAGES))
def test_withheld_stages_trace_lengths_only(stage: str) -> None:
    call = call_with(data_block("user_query", PRIVATE_MEMORY), stage=stage)

    assert trace_input(call) == f"[1 blocks, {len(str(call.user_blocks[0]))} characters withheld]"
    output = f'{{"text": "{PRIVATE_OUTPUT}"}}'
    assert trace_output(call, output) == f"[{len(output)} characters withheld]"


def test_the_trace_metadata_marker_withholds_a_call_in_any_stage() -> None:
    call = call_with(data_block("user_query", PRIVATE_MEMORY), metadata={CallMetadataKey.TRACE.value: WITHHELD_VALUE})

    assert PRIVATE_MEMORY not in trace_input(call)
    assert PRIVATE_OUTPUT not in trace_output(call, PRIVATE_OUTPUT)


def test_other_outputs_are_traced_redacted_and_bounded() -> None:
    call = call_with("x")

    assert trace_output(call, '{"title": "DNS"}') == '{"title": "DNS"}'
    assert len(trace_output(call, "y" * 10_000)) == 4_000


class Harness:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
        self.script = ScriptedCompletions([completion(answer)])
        monkeypatch.setattr(litellm, "acompletion", self.script)
        self.tracer = RecordingTracer()
        self.client = LiteLlmClient(
            routing=StaticRouting(routing_for(ANTHROPIC_MODEL)),
            ledger=InMemoryUsageLedger(),
            budget=StaticBudget(1_000_000),
            config=client_config(),
            tracer=self.tracer,
            sleep=Sleeps(),
            jitter=half_jitter,
        )

    @property
    def span(self) -> tuple[str, str, RecordingSpan]:
        return self.tracer.spans[0]


async def test_the_client_never_sends_memory_document_or_skill_text_to_the_tracer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = Harness(monkeypatch, valid_answer())
    call = call_with(
        data_block("user_query", "Explain tides"),
        data_block("user_memory", f"- fact: {PRIVATE_MEMORY}"),
        data_block("reference_document", PRIVATE_PASSAGE, attributes={"id": "c1", "source": "Atlas", "heading": "Rev"}),
        data_block("user_skill", PRIVATE_SKILL, attributes={"name": "house-style"}),
        data_block("feedback_comment", PRIVATE_COMMENT),
    )

    await harness.client.generate(call, Answer)

    _, summary, span = harness.span
    traced = summary + "".join(span.outputs)
    for secret in (PRIVATE_MEMORY, PRIVATE_PASSAGE, PRIVATE_SKILL, PRIVATE_COMMENT, "Atlas"):
        assert secret not in traced
    assert "Explain tides" in summary
    assert 'name="house-style"' in summary
    assert 'id="c1"' in summary
    assert span.outputs == [valid_answer()]


async def test_the_client_withholds_input_and_output_of_the_extraction_scan_and_search_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answer = Answer(title=PRIVATE_OUTPUT, score=1).model_dump_json(by_alias=True)
    traced: list[str] = []
    for stage, metadata in (("memory_extract", None), ("skills_scan", None), ("context", {"trace": "withheld"})):
        harness = Harness(monkeypatch, answer)
        call = call_with(data_block("user_query", PRIVATE_MEMORY), stage=stage, metadata=metadata)

        await harness.client.generate(call, Answer)

        _, summary, span = harness.span
        traced.append(summary + "".join(span.outputs))
        assert span.outputs[0].endswith("characters withheld]")

    assert all(PRIVATE_MEMORY not in text and PRIVATE_OUTPUT not in text for text in traced)
    assert all("characters withheld" in text for text in traced)


async def test_the_fake_client_follows_the_same_tracing_rule() -> None:
    tracer = RecordingTracer()
    llm = FakeLlm(fixtures_root=FIXTURES_ROOT, ledger=InMemoryUsageLedger(), budget=StaticBudget(10**6), tracer=tracer)
    memory = data_block("user_memory", PRIVATE_MEMORY)
    ordinary = make_call(LlmTask.GUARD, user=(memory,), call_context=contextual("plan"))
    scan = make_call(LlmTask.GUARD, user=(memory,), call_context=contextual("skills_scan"))

    await llm.generate(ordinary, GuardDecision)
    await llm.generate(scan, GuardDecision)

    (_, ordinary_summary, ordinary_span), (_, scan_summary, scan_span) = tracer.spans
    assert PRIVATE_MEMORY not in ordinary_summary
    assert ordinary_span.outputs[0].startswith("{")
    assert scan_summary.endswith("characters withheld]")
    assert scan_span.outputs[0].endswith("characters withheld]")
