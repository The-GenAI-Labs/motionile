import pytest
from pydantic import ValidationError

from motionile.engine.ai.memory import MAX_CANDIDATE_CHARS, MemoryExtraction
from motionile.engine.ai.prompts import PROMPT_KEYS, load_prompt_sources


def test_the_extraction_prompt_is_shipped_and_declares_only_the_canary() -> None:
    sources = {source.key: source for source in load_prompt_sources()}

    assert "memory.extract" in PROMPT_KEYS
    assert sources["memory.extract"].variables == ("canary",)


def test_the_extraction_schema_reads_camel_case_and_strips_whitespace() -> None:
    parsed = MemoryExtraction.model_validate_json(
        '{"candidates": [{"kind": "fact", "content": "  Teaches grade 9.  "}]}'
    )

    assert parsed.candidates[0].content == "Teaches grade 9."
    assert parsed.candidates[0].kind == "fact"


@pytest.mark.parametrize(
    "payload",
    [
        '{"candidates": [{"kind": "secret", "content": "x"}]}',
        '{"candidates": [{"kind": "fact", "content": ""}]}',
        '{"candidates": [{"kind": "fact", "content": "x", "extra": 1}]}',
        '{"candidates": [], "extra": 1}',
        '{"candidates": [{"kind": "fact", "content": "' + "x" * (MAX_CANDIDATE_CHARS + 1) + '"}]}',
        '{"candidates": [' + ",".join(['{"kind": "fact", "content": "x"}'] * 11) + "]}",
    ],
)
def test_the_extraction_schema_rejects_malformed_output(payload: str) -> None:
    with pytest.raises(ValidationError):
        MemoryExtraction.model_validate_json(payload)


def test_an_empty_candidate_list_is_valid() -> None:
    assert MemoryExtraction.model_validate_json('{"candidates": []}').candidates == []
