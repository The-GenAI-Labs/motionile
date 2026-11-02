import json
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from tests.unit.engine.ai.support import clean_storyboard, scene, storyboard

from motionile.engine.ai.citations import (
    RENAMED_SCENE_ID,
    append_sources_card,
    apply_citations,
    preserve_citations,
    prompt_json,
    rename_reserved_scene,
    sources_card_applies,
    without_sources_card,
)
from motionile.engine.ai.storyboard import (
    MAX_CITATIONS,
    MAX_SCENES,
    SOURCES_SCENE_ID,
    Storyboard,
    StoryboardExpectation,
    StoryboardIssueCode,
    StoryboardLimits,
    validate_storyboard,
)

LIMITS = StoryboardLimits()
EXPECTATION = StoryboardExpectation(20_000, ["16:9", "9:16"], "en", "minimal-dark")


def restricted(allowed: set[UUID]) -> StoryboardExpectation:
    return StoryboardExpectation(20_000, ["16:9", "9:16"], "en", "minimal-dark", citation_ids=allowed)


def cited(*chunk_ids: UUID) -> Storyboard:
    board = clean_storyboard()
    first = board.scenes[0].model_copy(update={"citations": list(chunk_ids)})
    return Storyboard.model_validate(
        board.model_dump() | {"scenes": [first.model_dump(), board.scenes[1].model_dump()], "version": 2}
    )


def test_a_version_one_document_parses_unchanged_and_dumps_without_surprises() -> None:
    raw = clean_storyboard().model_dump_json(by_alias=True)

    parsed = Storyboard.model_validate_json(raw)

    assert parsed.version == 1
    assert all(item.citations == [] for item in parsed.scenes)
    assert parsed == clean_storyboard()


def test_a_version_two_document_carries_citations_in_camel_case() -> None:
    chunk = uuid4()

    parsed = Storyboard.model_validate_json(cited(chunk).model_dump_json(by_alias=True))

    assert parsed.version == 2
    assert parsed.scenes[0].citations == [chunk]
    assert parsed.cited_chunk_ids == [chunk]
    assert json.loads(parsed.model_dump_json(by_alias=True))["scenes"][0]["citations"] == [str(chunk)]


def test_citations_imply_version_two_even_when_the_model_wrote_one() -> None:
    document = clean_storyboard().model_dump(by_alias=True, mode="json")
    document["version"] = 1
    document["scenes"][0]["citations"] = [str(uuid4())]

    assert Storyboard.model_validate(document).version == 2


def test_a_version_two_document_without_citations_is_valid() -> None:
    document = clean_storyboard().model_dump(by_alias=True, mode="json")
    document["version"] = 2

    assert Storyboard.model_validate(document).version == 2


def test_version_three_is_rejected() -> None:
    document = clean_storyboard().model_dump(by_alias=True, mode="json")
    document["version"] = 3

    with pytest.raises(ValidationError):
        Storyboard.model_validate(document)


def test_citations_are_unique_bounded_and_uuids() -> None:
    document = clean_storyboard().model_dump(by_alias=True, mode="json")
    repeated = str(uuid4())
    for citations in ([repeated, repeated], [str(uuid4()) for _ in range(MAX_CITATIONS + 1)], ["not-a-uuid"]):
        document["scenes"][0]["citations"] = citations
        with pytest.raises(ValidationError):
            Storyboard.model_validate(document)
    document["scenes"][0]["citations"] = [str(uuid4()) for _ in range(MAX_CITATIONS)]
    assert len(Storyboard.model_validate(document).scenes[0].citations) == MAX_CITATIONS


def test_the_prompt_json_of_a_version_one_document_matches_the_plain_dump() -> None:
    board = clean_storyboard()
    plain = board.model_dump(mode="json", by_alias=True)
    for item in plain["scenes"]:
        del item["citations"]

    assert prompt_json(board) == json.dumps(plain, ensure_ascii=False, separators=(",", ":"))
    assert '"citations"' not in prompt_json(board)
    assert prompt_json(board).startswith('{"version":1,"title":')


def test_the_prompt_json_keeps_citations_when_there_are_any() -> None:
    chunk = uuid4()

    document = json.loads(prompt_json(cited(chunk)))

    assert document["scenes"][0]["citations"] == [str(chunk)]
    assert "citations" not in document["scenes"][1]


def test_the_validator_flags_citations_outside_the_allowed_set() -> None:
    known, unknown = uuid4(), uuid4()

    issues = validate_storyboard(cited(known, unknown), restricted({known}), LIMITS)

    (issue,) = [issue for issue in issues if issue.code is StoryboardIssueCode.CITATION_UNKNOWN]
    assert issue.scene_id == "hook"
    assert issue.detail == {"unknown": 1}
    assert str(unknown) not in issue.message


def test_the_validator_accepts_citations_inside_the_allowed_set() -> None:
    known = uuid4()

    issues = validate_storyboard(cited(known), restricted({known}), LIMITS)

    assert StoryboardIssueCode.CITATION_UNKNOWN not in {issue.code for issue in issues}


def test_the_validator_skips_citations_when_no_set_is_given() -> None:
    issues = validate_storyboard(cited(uuid4()), EXPECTATION, LIMITS)

    assert StoryboardIssueCode.CITATION_UNKNOWN not in {issue.code for issue in issues}


def test_apply_citations_drops_what_was_not_retrieved_and_counts_it() -> None:
    kept, dropped = uuid4(), uuid4()

    normalized, report = apply_citations(cited(kept, dropped), {kept})

    assert normalized.scenes[0].citations == [kept]
    assert report.cited_scenes == 1
    assert report.dropped == 1
    assert normalized.version == 2


def test_apply_citations_without_retrieved_chunks_returns_version_one() -> None:
    normalized, report = apply_citations(cited(uuid4()), set())

    assert normalized.version == 1
    assert normalized.cited_chunk_ids == []
    assert report.dropped == 1


def test_apply_citations_marks_version_two_when_chunks_exist_even_without_citations() -> None:
    normalized, report = apply_citations(clean_storyboard(), {uuid4()})

    assert normalized.version == 2
    assert report.cited_scenes == 0


def test_user_edits_keep_citations_on_untouched_scenes_only() -> None:
    chunk = uuid4()
    previous = cited(chunk)
    edited_document = previous.model_dump()
    for item in edited_document["scenes"]:
        item["citations"] = []
    edited_document["version"] = 1
    edited = Storyboard.model_validate(edited_document)
    changed_scene = edited.scenes[0].model_copy(update={"narration": "A brand new thing to say about the matter."})
    reworded = Storyboard.model_validate(
        edited.model_dump() | {"scenes": [changed_scene.model_dump(), edited.scenes[1].model_dump()]}
    )

    kept = preserve_citations(previous, edited)
    lost = preserve_citations(previous, reworded)

    assert kept.scenes[0].citations == [chunk]
    assert kept.version == 2
    assert lost.scenes[0].citations == []


def test_the_sources_card_is_appended_once_after_the_model_scenes() -> None:
    with_card = append_sources_card(cited(uuid4()))

    assert [item.id for item in with_card.scenes] == ["hook", "recap", SOURCES_SCENE_ID]
    assert with_card.scenes[-1].position == 2
    assert with_card.scenes[-1].is_sources_card
    assert with_card.version == 2
    assert append_sources_card(with_card) == with_card
    assert append_sources_card(clean_storyboard()) == clean_storyboard()


def test_the_card_is_not_added_when_the_storyboard_is_full() -> None:
    scenes = [scene(f"part-{position}", position, "Short words that fit in here.") for position in range(MAX_SCENES)]
    scenes[0] = scenes[0].model_copy(update={"citations": [uuid4()]})
    full = storyboard(*scenes)

    assert append_sources_card(full) == full


def test_the_card_is_ignored_by_the_deterministic_validator() -> None:
    chunk = uuid4()
    original = cited(chunk)
    with_card = append_sources_card(original)

    without = {issue.code for issue in validate_storyboard(original, EXPECTATION, LIMITS)}
    with_it = {issue.code for issue in validate_storyboard(with_card, EXPECTATION, LIMITS)}

    assert with_it == without
    assert with_card.planned_total_ms == original.scene_total_ms
    assert with_card.scene_total_ms > with_card.planned_total_ms


def test_the_card_does_not_count_toward_the_scene_limits() -> None:
    scenes = [scene(f"part-{position}", position, "Short words that fit in here.") for position in range(11)]
    scenes[0] = scenes[0].model_copy(update={"citations": [uuid4()]})
    tight = StoryboardLimits(max_scenes=11)

    full = append_sources_card(storyboard(*scenes))
    codes = {issue.code for issue in validate_storyboard(full, EXPECTATION, tight)}

    assert len(full.scenes) == 12
    assert StoryboardIssueCode.SCENE_COUNT not in codes


def test_stripping_the_card_restores_the_model_storyboard() -> None:
    original = cited(uuid4())

    stripped = without_sources_card(append_sources_card(original))

    assert stripped == original
    assert without_sources_card(original) is original


def test_a_model_scene_that_uses_the_reserved_id_is_renamed() -> None:
    document = clean_storyboard().model_dump()
    document["scenes"][1]["id"] = SOURCES_SCENE_ID

    renamed = rename_reserved_scene(Storyboard.model_validate(document))

    assert [item.id for item in renamed.scenes] == ["hook", RENAMED_SCENE_ID]
    assert rename_reserved_scene(clean_storyboard()) == clean_storyboard()


@pytest.mark.parametrize(
    ("target", "expected"),
    [(60_000, True), (115_000, True), (116_000, False), (120_000, False)],
)
def test_the_card_needs_room_below_the_maximum_duration(target: int, expected: bool) -> None:
    assert sources_card_applies(target, 120_000) is expected
