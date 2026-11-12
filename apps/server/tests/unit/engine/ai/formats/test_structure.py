import pytest
from tests.unit.engine.ai.formats.support import BoardDraft, SceneDraft, board, product, spec

from motionile.engine.ai.formats.structure import step_number, step_problem, structure_issues
from motionile.engine.ai.storyboard import StoryboardIssueCode, StoryboardLimits

LIMITS = StoryboardLimits()


def promo(*scenes: SceneDraft, duration_ms: int | None = None) -> list[StoryboardIssueCode]:
    storyboard = board(BoardDraft(scenes, duration_ms=duration_ms))
    return [issue.code for issue in structure_issues(storyboard, spec("promo-ad"), fields=product(), limits=LIMITS)]


HOOK = SceneDraft("hook", "Hate slow mornings? Try this.", ["Hate slow mornings?"])
BENEFIT = SceneDraft("benefit", "Brewly brews overnight in the fridge.", ["Overnight brew"])
CTA = SceneDraft("cta", "Shop the kit today.", ["Shop the kit"])


def test_a_well_formed_promo_has_no_structure_issues() -> None:
    assert promo(HOOK, BENEFIT, CTA, duration_ms=15_000) == []


def test_a_long_opening_sentence_lands_the_hook_too_late() -> None:
    late = SceneDraft("hook", "Every single morning you wait far too long for coffee.", ["Slow mornings"])

    storyboard = board(BoardDraft([late, BENEFIT, CTA], duration_ms=15_000))
    (issue,) = structure_issues(storyboard, spec("promo-ad"), fields=product(), limits=LIMITS)

    assert issue.code is StoryboardIssueCode.HOOK_TOO_LATE
    assert issue.scene_id == "hook"
    assert issue.detail == {"words": 10, "spokenMs": 3571, "windowMs": 2000}


def test_five_words_fit_two_seconds_and_six_do_not() -> None:
    five = SceneDraft("hook", "Your mornings deserve better coffee. Really.", ["Better mornings"])
    six = SceneDraft("hook", "Your mornings deserve much better coffee.", ["Better mornings"])

    assert promo(five, BENEFIT, CTA, duration_ms=15_000) == []
    assert promo(six, BENEFIT, CTA, duration_ms=15_000) == [StoryboardIssueCode.HOOK_TOO_LATE]


def test_a_hook_without_on_screen_text_is_too_late() -> None:
    silent = SceneDraft("hook", "Hate slow mornings?")

    assert promo(silent, BENEFIT, CTA, duration_ms=15_000) == [StoryboardIssueCode.HOOK_TOO_LATE]


def test_formats_without_a_hook_window_skip_the_hook_check() -> None:
    storyboard = board(
        BoardDraft(
            [SceneDraft("intro", "A long opening sentence that takes its time to arrive anywhere."), CTA],
            video_type="quote-card",
            duration_ms=15_000,
        )
    )

    assert structure_issues(storyboard, spec("quote-card"), limits=LIMITS) == []


@pytest.mark.parametrize(
    ("scenes", "expected"),
    [
        ([HOOK, BENEFIT, SceneDraft("cta", "Visit us.", ["Visit us"])], [StoryboardIssueCode.CTA_COUNT]),
        (
            [HOOK, SceneDraft("benefit", "Shop the kit now.", ["Overnight brew"]), CTA],
            [StoryboardIssueCode.CTA_COUNT],
        ),
        ([HOOK, CTA, BENEFIT], [StoryboardIssueCode.CTA_POSITION]),
        ([HOOK, BENEFIT, SceneDraft("cta", "Go on.", ["SHOP  THE   KIT"])], []),
    ],
)
def test_the_call_to_action_appears_once_in_the_final_scene(
    scenes: list[SceneDraft], expected: list[StoryboardIssueCode]
) -> None:
    assert promo(*scenes, duration_ms=15_000) == expected


def test_the_duration_must_stay_within_the_presets() -> None:
    assert promo(HOOK, BENEFIT, CTA, duration_ms=45_000) == [StoryboardIssueCode.DURATION_PRESET]
    assert promo(HOOK, BENEFIT, CTA, duration_ms=10_000) == [StoryboardIssueCode.DURATION_PRESET]
    assert promo(HOOK, BENEFIT, CTA, duration_ms=30_000) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1. Install the tool", 1),
        ("2) Create the config", 2),
        ("Step 3: Push", 3),
        ("tip 4 - Sleep", 4),
        ("#5 Park your phone", 5),
        ("10. Ship it", 10),
        ("4 tips for better sleep", None),
        ("2.5 million users", None),
        ("2024 results", None),
        ("Goal: push without a password", None),
    ],
)
def test_step_numbers_need_a_step_marker(text: str, expected: int | None) -> None:
    scene = board(BoardDraft([SceneDraft("a", "Words.", [text]), CTA])).scenes[0]

    assert step_number(scene) == expected


@pytest.mark.parametrize(
    ("numbers", "expected"),
    [
        ([None, 1, 2, 3, None], None),
        ([1, 2], None),
        ([None, 1], "too_few_steps"),
        ([None, 1, None, 2], "unnumbered_scene_between_steps"),
        ([None, 1, 3, 2], "steps_out_of_order"),
        ([None, 2, 3], "steps_out_of_order"),
        ([None, None, 1, 2], "too_many_framing_scenes"),
        ([1, 2, None, None], "too_many_framing_scenes"),
    ],
)
def test_step_problems(numbers: list[int | None], expected: str | None) -> None:
    assert step_problem(numbers) == expected


def test_a_tutorial_needs_numbered_step_scenes() -> None:
    numbered = [
        SceneDraft("goal", "Here is the goal.", ["Goal: push without a password"], duration_ms=8_000),
        SceneDraft("one", "Generate a key.", ["1. Generate a key"], duration_ms=8_000),
        SceneDraft("two", "Add it to the agent.", ["2. Add it to the agent"], duration_ms=8_000),
        SceneDraft("check", "Test it.", ["Test the connection"], duration_ms=8_000),
    ]
    unnumbered = [*numbered[:2], SceneDraft("two", "Add it.", ["Add it to the agent"], duration_ms=8_000)]

    good = board(BoardDraft(numbered, video_type="tutorial-how-to", aspects=["16:9"]))
    bad = board(BoardDraft(unnumbered, video_type="tutorial-how-to", aspects=["16:9"], duration_ms=32_000))

    assert structure_issues(good, spec("tutorial-how-to")) == []
    (issue,) = structure_issues(bad, spec("tutorial-how-to"))
    assert issue.code is StoryboardIssueCode.STEPS_UNNUMBERED
    assert issue.detail["reason"] == "too_few_steps"


def test_brand_scenes_are_ignored_by_the_structure_checks() -> None:
    intro = SceneDraft("brand-intro", "Brewly presents a new way to start the day.", ["Brewly"])
    outro = SceneDraft("brand-outro", "Brewly.", ["Brewly"])

    assert promo(intro, HOOK, BENEFIT, CTA, outro, duration_ms=20_000) == []
