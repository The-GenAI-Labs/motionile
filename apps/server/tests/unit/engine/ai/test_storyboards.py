import json
from collections.abc import Sequence
from typing import Any

import pytest
from pydantic import ValidationError
from tests.unit.engine.ai.formats.support import (
    BoardDraft,
    ClaimDraft,
    SceneDraft,
    board,
    board_document,
    media_request,
    product,
    spec,
)

from motionile.engine.ai.claims import ClaimInputs
from motionile.engine.ai.formats import DataTableFields, FormatFieldsValue
from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.storyboard import (
    MediaLimits,
    Storyboard,
    StoryboardExpectation,
    StoryboardIssue,
    StoryboardLimits,
)
from motionile.engine.ai.storyboard_v3 import StoryboardV3
from motionile.engine.ai.storyboards import (
    STORYBOARD_VERSIONS,
    format_issues,
    read_storyboard,
    read_storyboard_json,
    validate_any_storyboard,
)

LIMITS = StoryboardLimits()
HOOK = SceneDraft("hook", "Hate slow mornings? Try this.", ["Hate slow mornings?"])
BENEFIT = SceneDraft("benefit", "Brewly brews overnight in the fridge.", ["Overnight brew"])
CTA = SceneDraft("cta", "Shop the kit today.", ["Shop the kit"])
PROMO = BoardDraft(
    [HOOK, BENEFIT, CTA],
    duration_ms=15_000,
    claims=[ClaimDraft("overnight", "Brews overnight in the fridge.", ["benefit"])],
)
PROMO_INPUTS = ClaimInputs(user_text="Advertise the Brewly Cold Brew Kit. It brews overnight in the fridge.")
TABLE = DataTableFields.model_validate(
    {
        "kind": "data_table",
        "columns": ["Year", "Rainfall (mm)"],
        "rows": [["2021", "820"], ["2022", "760"], ["2023", "690"]],
        "sourceNote": "District weather office annual report",
    }
)
TABLE_INPUTS = ClaimInputs(
    user_text="Explain our rainfall table.\nYear | Rainfall (mm)\n2021 | 820\n2022 | 760\n2023 | 690"
)
V2_EXCLUDED: Any = {
    "version": True,
    "video_type": True,
    "claims": True,
    "brand_profile_id": True,
    "scenes": {"__all__": {"media_requests"}},
}


def expectation(  # noqa: PLR0913
    slug: str = "promo-ad",
    *,
    video_type: str | None = None,
    fields: FormatFieldsValue | None = None,
    inputs: ClaimInputs | None = PROMO_INPUTS,
    media_limits: MediaLimits | None = None,
    duration_ms: int = 15_000,
    aspects: Sequence[AspectName] = ("9:16",),
) -> StoryboardExpectation:
    return StoryboardExpectation(
        duration_ms=duration_ms,
        aspects=list(aspects),
        language="en",
        style="minimal-dark",
        video_type=video_type or slug,
        format_spec=spec(slug),
        format_fields=fields if fields is not None or slug != "promo-ad" else product(),
        claim_inputs=inputs,
        media_limits=media_limits,
    )


def codes(issues: Sequence[StoryboardIssue]) -> list[str]:
    return [issue.code.value for issue in issues]


def v2_document() -> dict[str, Any]:
    return board(PROMO).model_dump(mode="json", by_alias=True, exclude=V2_EXCLUDED)


def test_the_reader_picks_the_model_by_version() -> None:
    v1 = read_storyboard(v2_document())
    v3 = read_storyboard(board_document(PROMO))

    assert isinstance(v1, Storyboard)
    assert v1.version == 1
    assert isinstance(v3, StoryboardV3)
    assert read_storyboard(v3) is v3
    assert read_storyboard(v1) is v1
    assert isinstance(read_storyboard_json(json.dumps(board_document(PROMO))), StoryboardV3)
    assert STORYBOARD_VERSIONS == (1, 2, 3)


def test_a_cited_unversioned_storyboard_still_reads_as_version_two() -> None:
    document = v2_document()
    document["scenes"][0]["citations"] = ["0199eb00-0000-7000-8000-00000000c001"]

    storyboard = read_storyboard(document)

    assert isinstance(storyboard, Storyboard)
    assert storyboard.version == 2


def test_a_version_three_document_must_carry_its_video_type() -> None:
    document = board_document(PROMO)
    document.pop("videoType")

    with pytest.raises(ValidationError):
        read_storyboard(document)


def test_a_well_formed_promo_has_no_format_issues() -> None:
    assert format_issues(board(PROMO), expectation(), LIMITS) == []


def test_the_full_validation_keeps_the_base_checks() -> None:
    issues = validate_any_storyboard(board(PROMO), expectation(aspects=("16:9",)), LIMITS)

    assert "aspects_mismatch" in codes(issues)


def test_a_promotional_type_needs_storyboard_three_but_the_explainer_does_not() -> None:
    legacy = read_storyboard(v2_document())

    assert codes(format_issues(legacy, expectation(), LIMITS)) == ["storyboard_version"]
    assert format_issues(legacy, expectation("educational-explainer", inputs=None), LIMITS) == []


def test_the_video_type_must_match_the_job() -> None:
    issues = format_issues(board(PROMO), expectation(video_type="feature-highlight"), LIMITS)

    assert codes(issues) == ["video_type_mismatch"]


@pytest.mark.parametrize(
    ("limits", "requests", "expected"),
    [
        (None, 4, []),
        (None, 5, ["media_requests_limit"]),
        (MediaLimits(8), 4, []),
        (MediaLimits(2), 3, ["media_requests_limit"]),
        (MediaLimits(0), 1, ["media_requests_limit"]),
    ],
)
def test_media_requests_respect_the_format_and_the_job_limit(
    limits: MediaLimits | None, requests: int, expected: list[str]
) -> None:
    media = [media_request(f"m{index}") for index in range(requests)]
    scenes = [
        HOOK,
        SceneDraft("benefit", BENEFIT.narration, BENEFIT.on_screen, media=media[:3]),
        SceneDraft("cta", CTA.narration, CTA.on_screen, media=media[3:]),
    ]
    storyboard = board(BoardDraft(scenes, duration_ms=15_000, claims=PROMO.claims))

    assert codes(format_issues(storyboard, expectation(media_limits=limits), LIMITS)) == expected


def test_media_limits_take_the_smaller_cap() -> None:
    assert MediaLimits(8).cap_for(spec("promo-ad")) == 4
    assert MediaLimits(2).cap_for(spec("product-demo")) == 2
    assert MediaLimits(-1).cap_for(None) == 0


def test_an_invented_figure_in_a_promo_is_rejected() -> None:
    boasting = SceneDraft("benefit", "Loved by 10,000 customers every day.", ["10,000 fans"])
    storyboard = board(BoardDraft([HOOK, boasting, CTA], duration_ms=15_000))

    assert codes(format_issues(storyboard, expectation(), LIMITS)) == ["claim_unsupported", "claim_missing"]


def test_honesty_checks_need_claim_inputs() -> None:
    boasting = SceneDraft("benefit", "Loved by 10,000 customers every day.", ["10,000 fans"])
    storyboard = board(BoardDraft([HOOK, boasting, CTA], duration_ms=15_000))

    assert format_issues(storyboard, expectation(inputs=None), LIMITS) == []


def test_a_data_story_may_state_differences_computed_from_the_table() -> None:
    scenes = [
        SceneDraft("headline", "Rainfall fell for the third year.", ["Rainfall fell three years in a row"], 10_000),
        SceneDraft("chart", "From 820 millimetres in 2021 to 690 in 2023.", ["820", "760", "690"], 10_000),
        SceneDraft("change", "A drop of 130 millimetres, about 16 percent.", ["-130 mm"], 10_000),
    ]
    claims = [
        ClaimDraft("values", "Rainfall was 820, 760 and 690 millimetres from 2021 to 2023.", ["chart"]),
        ClaimDraft("drop", "Rainfall dropped by 130 millimetres, about 16 percent.", ["change"]),
    ]
    storyboard = board(BoardDraft(scenes, video_type="data-story", aspects=["16:9"], claims=claims))
    data = expectation("data-story", fields=TABLE, inputs=TABLE_INPUTS, duration_ms=30_000, aspects=("16:9",))
    invented = board(
        BoardDraft(
            [*scenes[:2], SceneDraft("change", "Next year it will be 600.", ["600"], 10_000)],
            video_type="data-story",
            aspects=["16:9"],
            claims=claims[:1],
        )
    )

    assert format_issues(storyboard, data, LIMITS) == []
    assert codes(format_issues(invented, data, LIMITS)) == ["claim_unsupported", "claim_missing"]


def test_a_tutorial_may_number_its_steps_without_claims() -> None:
    scenes = [
        SceneDraft("goal", "Here is the goal.", ["Goal: push without a password"], 8_000),
        SceneDraft("one", "Generate a key.", ["1. Generate a key"], 8_000),
        SceneDraft("two", "Add it to the agent.", ["2. Add it to the agent"], 8_000),
        SceneDraft("check", "Test it.", ["Test the connection"], 8_000),
    ]
    storyboard = board(BoardDraft(scenes, video_type="tutorial-how-to", aspects=["16:9"]))
    tutorial = expectation(
        "tutorial-how-to",
        inputs=ClaimInputs(user_text="How do I set up SSH keys?"),
        duration_ms=32_000,
        aspects=("16:9",),
    )

    assert format_issues(storyboard, tutorial, LIMITS) == []
