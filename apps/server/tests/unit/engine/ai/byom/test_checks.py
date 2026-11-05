import pytest
from pydantic import ValidationError
from tests.scene_support import load_scene_fixture
from tests.unit.engine.ai.support import clean_storyboard, scene, storyboard

from motionile.engine.ai.byom import (
    coverage_problems,
    estimated_narration,
    estimated_total_ms,
    module_problems,
    reserved_scene_problems,
    scene_estimates,
    schema_problems,
    total_rate_warnings,
)
from motionile.engine.ai.storyboard import Storyboard, StoryboardLimits

LIMITS = StoryboardLimits()


def test_estimates_use_the_nominal_pace_for_every_scene() -> None:
    board = clean_storyboard()

    estimates = scene_estimates(board, LIMITS)

    assert [estimate.scene_id for estimate in estimates] == ["hook", "recap"]
    first = estimates[0]
    assert first.words == board.scenes[0].word_count
    assert first.estimated_ms == LIMITS.spoken_duration_ms(board.scenes[0].narration)
    assert first.words_per_second == round(first.words / 10, 3)
    assert estimated_total_ms(estimates) == sum(estimate.estimated_ms for estimate in estimates)


def test_the_estimated_narration_follows_the_scene_targets_and_spreads_every_word() -> None:
    board = clean_storyboard()

    narration = estimated_narration(board, LIMITS)

    assert [item.id for item in narration.scenes] == ["hook", "recap"]
    assert [item.duration_ms for item in narration.scenes] == [10_000, 10_000]
    assert narration.total_duration_ms == 20_000
    second = narration.scenes[1]
    assert second.start_ms == 10_000
    assert len(second.words) == board.scenes[1].word_count
    assert second.words[0].scene_start_ms == 0
    assert second.words[-1].scene_end_ms <= second.duration_ms
    assert all(word.start_ms >= second.start_ms for word in second.words)


def test_the_sources_scene_id_is_reserved_for_submissions() -> None:
    board = storyboard(
        scene("hook", 0, " ".join(["word"] * 24)),
        scene("sources", 1, " ".join(["word"] * 24)),
    )

    problems = reserved_scene_problems(board)

    assert [(problem.code, problem.path) for problem in problems] == [("reserved_scene_id", "storyboard.scenes.1")]


def test_coverage_reports_missing_unexpected_and_duplicate_modules() -> None:
    board = clean_storyboard()
    modules = [
        load_scene_fixture("default", "hook"),
        load_scene_fixture("default", "hook"),
        load_scene_fixture("default", "extra"),
    ]

    problems = coverage_problems(board, modules)

    assert {problem.code for problem in problems} == {"module_missing", "module_unexpected", "module_duplicate"}
    assert next(problem.path for problem in problems if problem.code == "module_missing") == "storyboard.scenes.1"
    assert next(problem.path for problem in problems if problem.code == "module_unexpected") == "scenes.2"


def test_complete_coverage_has_no_problems() -> None:
    board = clean_storyboard()

    assert coverage_problems(board, [load_scene_fixture("default", item.id) for item in board.scenes]) == []


def test_module_problems_carry_the_static_check_codes_and_the_module_index() -> None:
    problems = module_problems([load_scene_fixture("default", "hook"), load_scene_fixture("broken-syntax", "recap")])

    assert problems
    assert {problem.path for problem in problems} == {"scenes.1"}
    assert "builder_syntax" in {problem.code for problem in problems}


def test_total_rate_warnings_flag_a_narration_that_is_too_slow_overall() -> None:
    slow = storyboard(scene("hook", 0, "Just a few words here."), scene("recap", 1, "And a few more."))

    warnings = total_rate_warnings(slow, LIMITS)

    assert [warning.code for warning in warnings] == ["total_speaking_rate_low"]
    paced = storyboard(scene("hook", 0, " ".join(["word"] * 24)), scene("recap", 1, " ".join(["word"] * 24)))
    assert total_rate_warnings(paced, LIMITS) == []


def test_schema_problems_point_at_the_failing_fields() -> None:
    raw = clean_storyboard().model_dump(mode="json", by_alias=True)
    raw["scenes"][0]["narration"] = ""
    raw["unknownField"] = True

    with pytest.raises(ValidationError) as caught:
        Storyboard.model_validate(raw)
    problems = schema_problems(caught.value)

    paths = {problem.path for problem in problems}
    assert "storyboard.scenes.0.narration" in paths
    assert "storyboard.unknownField" in paths
    assert {problem.code for problem in problems} == {"schema_invalid"}
