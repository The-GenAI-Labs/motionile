from uuid import uuid4

import pytest
from pydantic import ValidationError

from motionile.engine.ai.job_options import MAX_PINNED_SKILLS, MAX_SOURCES, JobOptions


def options(**overrides: object) -> JobOptions:
    document: dict[str, object] = {
        "durationSeconds": 60,
        "aspects": ["16:9"],
        "style": "minimal-dark",
        "voiceId": str(uuid4()),
        "language": "en",
    }
    return JobOptions.model_validate({**document, **overrides})


def preview(**overrides: object) -> JobOptions:
    base: dict[str, object] = {"durationSeconds": 10, "preview": True, "pinnedSkillIds": [str(uuid4())]}
    return options(**{**base, **overrides})


def test_new_fields_default_to_the_phase_nine_behaviour() -> None:
    plain = options()

    assert plain.source_ids == []
    assert plain.web_search is None
    assert plain.pinned_skill_ids == []
    assert plain.show_sources_card is False
    assert plain.preview is False


def test_the_wire_form_is_camel_case() -> None:
    source = uuid4()
    pin = uuid4()

    dumped = options(
        sourceIds=[str(source)], webSearch="on", pinnedSkillIds=[str(pin)], showSourcesCard=True
    ).model_dump(by_alias=True, mode="json")

    assert dumped["sourceIds"] == [str(source)]
    assert dumped["webSearch"] == "on"
    assert dumped["pinnedSkillIds"] == [str(pin)]
    assert dumped["showSourcesCard"] is True
    assert dumped["preview"] is False


def test_a_document_stored_before_this_phase_still_parses() -> None:
    stored = {
        "durationSeconds": 30,
        "aspects": ["9:16"],
        "style": "whiteboard",
        "voiceId": str(uuid4()),
        "voiceIsCloned": False,
        "language": "en-IN",
        "reviewStoryboard": True,
        "musicTrackId": None,
        "subtitles": True,
        "burnInSubtitles": False,
        "revision": None,
    }

    parsed = JobOptions.model_validate(stored)

    assert parsed.review_storyboard is True
    assert parsed.source_ids == []


@pytest.mark.parametrize("mode", ["auto", "on", "off", None])
def test_every_web_search_mode_is_accepted(mode: str | None) -> None:
    assert options(webSearch=mode).web_search == mode


def test_an_unknown_web_search_mode_is_rejected() -> None:
    with pytest.raises(ValidationError):
        options(webSearch="always")


def test_at_most_ten_unique_sources() -> None:
    options(sourceIds=[str(uuid4()) for _ in range(MAX_SOURCES)])
    with pytest.raises(ValidationError):
        options(sourceIds=[str(uuid4()) for _ in range(MAX_SOURCES + 1)])
    repeated = str(uuid4())
    with pytest.raises(ValidationError, match="unique"):
        options(sourceIds=[repeated, repeated])


def test_at_most_six_unique_pins() -> None:
    options(pinnedSkillIds=[str(uuid4()) for _ in range(MAX_PINNED_SKILLS)])
    with pytest.raises(ValidationError):
        options(pinnedSkillIds=[str(uuid4()) for _ in range(MAX_PINNED_SKILLS + 1)])
    repeated = str(uuid4())
    with pytest.raises(ValidationError, match="unique"):
        options(pinnedSkillIds=[repeated, repeated])


def test_unknown_fields_are_still_forbidden() -> None:
    with pytest.raises(ValidationError):
        options(pinned=True)


def test_a_valid_preview_keeps_its_shape() -> None:
    assert preview().preview is True


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"durationSeconds": 20}, "10 seconds"),
        ({"aspects": ["16:9", "9:16"]}, "one aspect"),
        ({"reviewStoryboard": True}, "skips the storyboard review"),
        ({"pinnedSkillIds": []}, "exactly one skill"),
        ({"pinnedSkillIds": [str(uuid4()), str(uuid4())]}, "exactly one skill"),
        ({"revision": {"instructions": "Shorter."}}, "not a revision"),
    ],
)
def test_a_preview_that_breaks_its_invariants_is_rejected(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        preview(**overrides)


def test_a_preview_reports_every_broken_invariant_at_once() -> None:
    with pytest.raises(ValidationError) as raised:
        preview(durationSeconds=30, aspects=["16:9", "1:1"])

    assert "10 seconds" in str(raised.value)
    assert "one aspect" in str(raised.value)


def test_burn_in_still_needs_subtitles() -> None:
    with pytest.raises(ValidationError):
        options(subtitles=False, burnInSubtitles=True)


def test_partial_overrides_keep_everything_else_and_revalidate() -> None:
    pin = uuid4()
    source = uuid4()
    parent = options(sourceIds=[str(source)], pinnedSkillIds=[str(pin)], webSearch="on", showSourcesCard=True)

    child = parent.with_changes({"duration_seconds": 30, "web_search": "off"})

    assert child.duration_seconds == 30
    assert child.web_search == "off"
    assert child.source_ids == [source]
    assert child.pinned_skill_ids == [pin]
    assert child.show_sources_card is True
    assert child.voice_id == parent.voice_id
    assert parent.duration_seconds == 60


def test_overrides_cannot_smuggle_an_invalid_value() -> None:
    parent = options()

    with pytest.raises(ValidationError):
        parent.with_changes({"duration_seconds": 5})
    with pytest.raises(ValidationError):
        parent.with_changes({"preview": True})
    with pytest.raises(ValidationError):
        parent.with_changes({"unknown": 1})


def test_overrides_can_turn_a_revision_on() -> None:
    child = options().with_changes({"revision": {"instructions": "Make it shorter.", "scene_ids": ["hook"]}})

    assert child.revision is not None
    assert child.revision.scene_ids == ["hook"]


def test_a_custom_render_is_an_explicit_option_that_defaults_to_none() -> None:
    assert options().custom_render is None
    custom = options(customRender={"autoRepair": True}, webSearch="off")

    assert custom.custom_render is not None
    assert custom.custom_render.auto_repair


@pytest.mark.parametrize(
    "conflict",
    [
        {"reviewStoryboard": True},
        {"webSearch": "auto"},
        {"pinnedSkillIds": [str(uuid4()), str(uuid4())]},
        {"revision": {"instructions": "Shorter"}},
    ],
)
def test_a_custom_render_refuses_options_that_need_the_planner(conflict: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="custom render"):
        options(customRender={"autoRepair": False}, **conflict)


def test_a_custom_render_may_search_the_web_show_a_sources_card_and_pin_its_style() -> None:
    custom = options(
        customRender={"autoRepair": False},
        webSearch="on",
        showSourcesCard=True,
        pinnedSkillIds=[str(uuid4())],
    )

    assert custom.web_search == "on"
    assert custom.show_sources_card
    assert len(custom.pinned_skill_ids) == 1
