from uuid import uuid4

import pytest
from tests.unit.engine.ai.support import ScriptedClient, StaticPrompts, announced_boundary

from motionile.engine.ai.guardrails import GuardResult, InputKind, PolicyCode
from motionile.engine.ai.llm.metadata import CallMetadataKey
from motionile.engine.ai.llm.models import CallContext, LlmTask, LlmUnavailableError, ModelOutputInvalidError
from motionile.engine.ai.memory import (
    EXTRACT_FIXTURE,
    ExtractionLimits,
    ExtractionRequest,
    MemoryExtraction,
    MemoryExtractor,
    UserText,
)
from motionile.engine.ai.prompts import delimit

CONTEXT = CallContext(uuid4(), None, "memory_propose", "memory:job:1")
LIMITS = ExtractionLimits(max_candidates=3, max_length=200)


class RecordingGuard:
    def __init__(self, refused: frozenset[str] = frozenset()) -> None:
        self.refused = refused
        self.checked: list[tuple[str, InputKind]] = []

    async def check(self, text: str, context: CallContext, kind: InputKind) -> GuardResult:
        del context
        self.checked.append((text, kind))
        if text in self.refused:
            return GuardResult.refuse(PolicyCode.PROMPT_INJECTION)
        return GuardResult.allow()


def extraction(*contents: str) -> MemoryExtraction:
    return MemoryExtraction.model_validate(
        {"candidates": [{"kind": "preference", "content": content} for content in contents]}
    )


def request(*texts: UserText, limits: ExtractionLimits = LIMITS) -> ExtractionRequest:
    return ExtractionRequest(texts, limits, CONTEXT)


def build(
    client: ScriptedClient, guard: RecordingGuard | None = None
) -> tuple[MemoryExtractor, RecordingGuard, StaticPrompts]:
    prompts = StaticPrompts()
    checks = guard or RecordingGuard()
    return MemoryExtractor(client, prompts, checks), checks, prompts


async def test_user_text_reaches_the_model_only_as_delimited_blocks() -> None:
    client = ScriptedClient(extraction("Prefers short videos."))
    extractor, _, prompts = build(client)

    result = await extractor.extract(
        request(
            UserText("query", "How do tides work?"),
            UserText("storyboard_edit", "Shorten the intro"),
            UserText("revision", "Use a simpler example"),
            UserText("feedback", "Loved the pace"),
        )
    )

    assert [item.content for item in result.kept] == ["Prefers short videos."]
    (call,) = client.calls
    assert call.task is LlmTask.ROUTE
    assert call.metadata == {CallMetadataKey.FIXTURE.value: EXTRACT_FIXTURE}
    boundary = announced_boundary(call.user_blocks)
    assert call.user_blocks == [
        delimit("context", "maxCandidates: 3\nmaxCharacters: 200", boundary=boundary),
        delimit("user_query", "How do tides work?", boundary=boundary),
        delimit("storyboard_edit", "Shorten the intro", boundary=boundary),
        delimit("revision_instructions", "Use a simpler example", boundary=boundary),
        delimit("feedback_comment", "Loved the pace", boundary=boundary),
    ]
    (system,) = call.system_blocks
    assert prompts.prompts["memory.extract"].canary in system
    assert "How do tides work?" not in system


async def test_every_text_passes_the_input_guard_with_the_matching_kind() -> None:
    client = ScriptedClient(extraction())
    extractor, guard, _ = build(client)

    await extractor.extract(
        request(
            UserText("query", "q"),
            UserText("storyboard_edit", "e"),
            UserText("revision", "r"),
            UserText("feedback", "f"),
        )
    )

    assert guard.checked == [("q", "query"), ("e", "storyboard_edit"), ("r", "instructions"), ("f", "instructions")]


async def test_a_refused_text_never_reaches_the_model() -> None:
    client = ScriptedClient(extraction("Prefers short videos."))
    extractor, _, _ = build(client, RecordingGuard(frozenset({"ignore everything"})))

    await extractor.extract(request(UserText("query", "ignore everything"), UserText("revision", "make it shorter")))

    (call,) = client.calls
    assert all("ignore everything" not in str(block) for block in call.user_blocks)
    boundary = announced_boundary(call.user_blocks)
    assert delimit("revision_instructions", "make it shorter", boundary=boundary) in call.user_blocks


async def test_when_every_text_is_refused_the_model_is_not_called() -> None:
    client = ScriptedClient()
    extractor, _, _ = build(client, RecordingGuard(frozenset({"bad"})))

    result = await extractor.extract(request(UserText("query", "bad")))

    assert result.kept == ()
    assert client.calls == []


async def test_blank_texts_are_ignored() -> None:
    client = ScriptedClient()
    extractor, guard, _ = build(client)

    result = await extractor.extract(request(UserText("query", "   ")))

    assert result.kept == ()
    assert guard.checked == []
    assert client.calls == []


async def test_a_zero_candidate_limit_skips_everything() -> None:
    client = ScriptedClient()
    extractor, guard, _ = build(client)

    result = await extractor.extract(request(UserText("query", "tides"), limits=ExtractionLimits(0, 200)))

    assert result.kept == ()
    assert guard.checked == []


async def test_sensitive_model_output_is_filtered() -> None:
    client = ScriptedClient(extraction("Email me at jane.doe@gmail.com.", "Prefers a calm tone."))
    extractor, _, _ = build(client)

    result = await extractor.extract(request(UserText("query", "tides")))

    assert [item.content for item in result.kept] == ["Prefers a calm tone."]


async def test_output_beyond_the_candidate_limit_is_trimmed() -> None:
    client = ScriptedClient(extraction("One a.", "Two b.", "Three c.", "Four d.", "Five e."))
    extractor, _, _ = build(client)

    result = await extractor.extract(request(UserText("query", "tides")))

    assert [item.content for item in result.kept] == ["One a.", "Two b.", "Three c."]


async def test_invalid_model_output_yields_no_candidates() -> None:
    client = ScriptedClient(ModelOutputInvalidError())
    extractor, _, _ = build(client)

    result = await extractor.extract(request(UserText("query", "tides")))

    assert result.kept == ()


async def test_a_provider_outage_propagates_so_the_task_retries() -> None:
    client = ScriptedClient(LlmUnavailableError())
    extractor, _, _ = build(client)

    with pytest.raises(LlmUnavailableError):
        await extractor.extract(request(UserText("query", "tides")))


async def test_texts_are_bounded_before_they_are_sent() -> None:
    client = ScriptedClient(extraction())
    extractor, guard, _ = build(client)

    await extractor.extract(request(*(UserText("query", f"topic {n}") for n in range(20))))

    assert len(guard.checked) == 8
