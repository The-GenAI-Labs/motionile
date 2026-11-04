import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from motionile.engine.ai.llm.fake import DEFAULT_FIXTURES, FIXTURE_DIRECTORIES
from motionile.engine.ai.llm.models import LlmTask
from motionile.engine.ai.llm.routing import DEFAULT_ROUTING, DEFAULT_ROUTING_JSON, SONNET, parse_routing

FIXTURES = Path(__file__).resolve().parents[4] / "fixtures" / "llm"


def test_a_stored_routing_written_before_the_article_task_still_parses_with_the_default_route() -> None:
    stored = json.loads(DEFAULT_ROUTING_JSON)
    del stored["routes"]["article"]

    parsed = parse_routing(json.dumps(stored))

    assert parsed.route(LlmTask.ARTICLE) == DEFAULT_ROUTING.route(LlmTask.ARTICLE)
    assert parsed.route(LlmTask.PLAN) == DEFAULT_ROUTING.route(LlmTask.PLAN)


def test_a_stored_route_wins_over_the_default() -> None:
    stored = json.loads(DEFAULT_ROUTING_JSON)
    stored["routes"]["article"]["primary"] = SONNET
    stored["routes"]["article"]["maxOutputTokens"] = 4096

    assert parse_routing(json.dumps(stored)).route(LlmTask.ARTICLE).max_output_tokens == 4096


def test_unknown_tasks_and_malformed_routes_are_still_rejected() -> None:
    stored = json.loads(DEFAULT_ROUTING_JSON)
    stored["routes"]["telepathy"] = stored["routes"]["plan"]
    with pytest.raises(ValidationError):
        parse_routing(json.dumps(stored))
    broken = json.loads(DEFAULT_ROUTING_JSON)
    broken["routes"]["caption"]["temperature"] = 9
    with pytest.raises(ValidationError):
        parse_routing(json.dumps(broken))


def test_the_article_route_has_room_for_a_long_answer() -> None:
    assert DEFAULT_ROUTING.route(LlmTask.ARTICLE).max_output_tokens >= 8_000
    assert (
        DEFAULT_ROUTING.route(LlmTask.CAPTION).max_output_tokens
        < DEFAULT_ROUTING.route(LlmTask.ARTICLE).max_output_tokens
    )


@pytest.mark.parametrize("task", [LlmTask.CAPTION, LlmTask.ARTICLE])
def test_the_fake_client_has_a_default_fixture_for_each_publishing_task(task: LlmTask) -> None:
    path = FIXTURES / FIXTURE_DIRECTORIES[task] / f"{DEFAULT_FIXTURES[task]}.json"

    assert path.is_file()
    assert json.loads(path.read_text(encoding="utf-8"))
