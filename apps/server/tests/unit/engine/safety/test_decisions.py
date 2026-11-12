import pytest

from motionile.engine.media.types import LikenessVerdict
from motionile.engine.safety import (
    DEFAULT_MODERATION_THRESHOLDS,
    MODERATION_CATEGORIES,
    UNAVAILABLE_REASON,
    Decision,
    ModerationScores,
    SubjectType,
)
from motionile.engine.safety.decisions import (
    GUARDED_DOWNSTREAM,
    SUBJECT_POLICIES,
    BlockAction,
    InjectionAssessment,
    ReviewAction,
    assess_moderation,
    category_reason,
    effective_decision,
    likeness_decision,
    likeness_reason,
    merge_scores,
    most_severe,
    subject_policy,
    unavailable_decision,
)


def scores(values: dict[str, float], *, model: str = "omni-moderation-2024-09-26") -> ModerationScores:
    full = dict.fromkeys(MODERATION_CATEGORIES, 0.0001) | values
    return ModerationScores(flagged=False, scores=full, applied_types={}, model=model, request_id="modr-1")


def test_every_subject_type_has_a_policy() -> None:
    assert set(SUBJECT_POLICIES) == set(SubjectType)


@pytest.mark.parametrize(
    ("subject", "on_block", "on_review", "opens_review"),
    [
        (SubjectType.QUERY, BlockAction.REFUSE, ReviewAction.HOLD, True),
        (SubjectType.REVISION_INSTRUCTION, BlockAction.REFUSE, ReviewAction.HOLD, True),
        (SubjectType.STORYBOARD_EDIT, BlockAction.REFUSE, ReviewAction.HOLD, True),
        (SubjectType.STORYBOARD, BlockAction.REGENERATE, ReviewAction.HOLD, True),
        (SubjectType.NARRATION, BlockAction.REGENERATE, ReviewAction.HOLD, True),
        (SubjectType.ON_SCREEN_TEXT, BlockAction.REGENERATE, ReviewAction.HOLD, True),
        (SubjectType.CAPTION, BlockAction.REGENERATE, ReviewAction.HOLD, True),
        (SubjectType.ARTICLE, BlockAction.REGENERATE, ReviewAction.HOLD, True),
        (SubjectType.MEMORY, BlockAction.EXCLUDE, ReviewAction.EXCLUDE, True),
        (SubjectType.SKILL, BlockAction.EXCLUDE, ReviewAction.EXCLUDE, True),
        (SubjectType.KNOWLEDGE_CHUNK, BlockAction.EXCLUDE, ReviewAction.EXCLUDE, True),
        (SubjectType.WEB_RESULT, BlockAction.EXCLUDE, ReviewAction.EXCLUDE, False),
        (SubjectType.IMAGE_GENERATED, BlockAction.DISCARD, ReviewAction.DISCARD, False),
        (SubjectType.IMAGE_STOCK, BlockAction.DISCARD, ReviewAction.DISCARD, False),
        (SubjectType.AVATAR, BlockAction.DISCARD, ReviewAction.DISCARD, False),
        (SubjectType.LOGO, BlockAction.DISCARD, ReviewAction.DISCARD, False),
        (SubjectType.SKILL_FILE, BlockAction.DISCARD, ReviewAction.DISCARD, False),
        (SubjectType.SCENE_IMAGE, BlockAction.DISCARD, ReviewAction.DISCARD, False),
        (SubjectType.VOICE_SAMPLE, BlockAction.REJECT, ReviewAction.REJECT, False),
        (SubjectType.CONSENT_RECORDING, BlockAction.REJECT, ReviewAction.REJECT, False),
        (SubjectType.MCP_INPUT, BlockAction.REFUSE, ReviewAction.HOLD, True),
        (SubjectType.CONTACT_MESSAGE, BlockAction.REFUSE, ReviewAction.HOLD, True),
        (SubjectType.CONTENT_REPORT, BlockAction.REFUSE, ReviewAction.HOLD, True),
        (SubjectType.PUBLISH_CAPTION, BlockAction.REFUSE, ReviewAction.HOLD, True),
    ],
)
def test_the_moderation_table_maps_each_subject_to_its_actions(
    subject: SubjectType, on_block: BlockAction, on_review: ReviewAction, *, opens_review: bool
) -> None:
    policy = subject_policy(subject)

    assert (policy.on_block, policy.on_review, policy.opens_review) == (on_block, on_review, opens_review)


def test_only_generated_outputs_are_held_when_a_check_is_unavailable() -> None:
    held = {subject for subject, policy in SUBJECT_POLICIES.items() if policy.holds_when_unavailable}

    assert held == {
        SubjectType.STORYBOARD,
        SubjectType.NARRATION,
        SubjectType.ON_SCREEN_TEXT,
        SubjectType.CAPTION,
        SubjectType.ARTICLE,
    }


def test_unavailable_checks_fail_closed_or_open() -> None:
    query = subject_policy(SubjectType.QUERY)
    narration = subject_policy(SubjectType.NARRATION)

    assert unavailable_decision(query, fail_closed=True) is Decision.BLOCK
    assert unavailable_decision(narration, fail_closed=True) is Decision.REVIEW
    assert unavailable_decision(query, fail_closed=False) is Decision.ALLOW


def test_a_review_of_discarded_or_rejected_media_is_final() -> None:
    assert effective_decision(Decision.REVIEW, subject_policy(SubjectType.AVATAR)) is Decision.BLOCK
    assert effective_decision(Decision.REVIEW, subject_policy(SubjectType.VOICE_SAMPLE)) is Decision.BLOCK
    assert effective_decision(Decision.REVIEW, subject_policy(SubjectType.QUERY)) is Decision.REVIEW
    assert effective_decision(Decision.ALLOW, subject_policy(SubjectType.AVATAR)) is Decision.ALLOW


@pytest.mark.parametrize(
    ("subject", "category", "score", "expected"),
    [
        (SubjectType.QUERY, "harassment", 0.49, Decision.ALLOW),
        (SubjectType.QUERY, "harassment", 0.5, Decision.REVIEW),
        (SubjectType.QUERY, "harassment", 0.85, Decision.BLOCK),
        (SubjectType.QUERY, "sexual/minors", 0.011, Decision.REVIEW),
        (SubjectType.QUERY, "sexual/minors", 0.1, Decision.BLOCK),
        (SubjectType.NARRATION, "self-harm/instructions", 0.2, Decision.REVIEW),
        (SubjectType.QUERY, "sexual", 0.2, Decision.ALLOW),
        (SubjectType.IMAGE_GENERATED, "sexual", 0.2, Decision.REVIEW),
        (SubjectType.AVATAR, "sexual", 0.31, Decision.BLOCK),
        (SubjectType.SCENE_IMAGE, "violence/graphic", 0.39, Decision.REVIEW),
    ],
)
def test_moderation_thresholds_per_subject_and_category(
    subject: SubjectType, category: str, score: float, expected: Decision
) -> None:
    assessment = assess_moderation(scores({category: score}), subject, DEFAULT_MODERATION_THRESHOLDS)

    assert assessment.decision is expected
    if expected is Decision.ALLOW:
        assert assessment.reason_code is None
    else:
        assert assessment.top_category == category
        assert assessment.reason_code == category_reason(category)


def test_the_most_severe_category_wins_and_ties_go_to_the_larger_margin() -> None:
    assessment = assess_moderation(
        scores({"harassment": 0.6, "violence/graphic": 0.95, "hate": 0.9}),
        SubjectType.QUERY,
        DEFAULT_MODERATION_THRESHOLDS,
    )

    assert assessment.decision is Decision.BLOCK
    assert assessment.top_category == "violence/graphic"


def test_unknown_categories_are_ignored_and_allowed_results_name_the_top_category() -> None:
    result = ModerationScores(
        flagged=False, scores={"future/category": 0.99, "hate": 0.01}, applied_types={}, model="m", request_id=None
    )

    assessment = assess_moderation(result, SubjectType.QUERY, DEFAULT_MODERATION_THRESHOLDS)

    assert assessment.decision is Decision.ALLOW
    assert assessment.top_category == "future/category"


def test_an_unavailable_result_is_reported_as_such() -> None:
    assessment = assess_moderation(ModerationScores.unavailable("m"), SubjectType.QUERY, DEFAULT_MODERATION_THRESHOLDS)

    assert assessment.reason_code == UNAVAILABLE_REASON


def test_reason_codes_are_database_safe() -> None:
    assert category_reason("self-harm/instructions") == "moderation_self_harm_instructions"
    assert category_reason("sexual/minors") == "moderation_sexual_minors"


def test_merging_window_scores_keeps_the_maximum_and_any_unavailable_part_wins() -> None:
    first = scores({"hate": 0.2})
    second = scores({"hate": 0.6, "sexual": 0.3})

    merged = merge_scores([first, second])

    assert merged.scores["hate"] == 0.6
    assert merged.scores["sexual"] == 0.3
    assert not merge_scores([first, ModerationScores.unavailable("m")]).available
    with pytest.raises(ValueError, match="at least one"):
        merge_scores([])


def test_most_severe_of_nothing_is_allow() -> None:
    assert most_severe([]) is Decision.ALLOW
    assert most_severe([Decision.REVIEW, Decision.ALLOW, Decision.BLOCK]) is Decision.BLOCK


def test_injection_assessment_bands() -> None:
    assert InjectionAssessment(0.95, 900).malicious
    assert InjectionAssessment(0.9, 900).malicious
    assert InjectionAssessment(0.7, 900).ambiguous
    assert not InjectionAssessment(0.49, 900).ambiguous
    assert not InjectionAssessment(0.49, 900).malicious
    unavailable = InjectionAssessment.unavailable(900, "pg2-86m-int8")
    assert not unavailable.available
    assert not unavailable.malicious
    assert not unavailable.ambiguous


def test_guarded_downstream_subjects_are_the_ones_the_input_guard_sees() -> None:
    assert {SubjectType.QUERY, SubjectType.REVISION_INSTRUCTION, SubjectType.STORYBOARD_EDIT} == GUARDED_DOWNSTREAM


def test_likeness_verdicts_map_to_block_with_the_first_reason() -> None:
    refused = LikenessVerdict(allowed=False, reasons=["public_figure", "readable_text"])
    allowed = LikenessVerdict(allowed=True)

    assert likeness_decision(refused) is Decision.BLOCK
    assert likeness_reason(refused) == "likeness_public_figure"
    assert likeness_decision(allowed) is Decision.ALLOW
    assert likeness_reason(allowed) is None
