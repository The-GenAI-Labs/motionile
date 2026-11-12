import hashlib
from datetime import UTC, datetime
from uuid import UUID

import pytest
from pydantic import ValidationError

from motionile.engine.safety import (
    CHECKS_NEVER_RELAXED_IN_PRODUCTION,
    DEFAULT_FAIL_CLOSED,
    DEFAULT_MODERATION_THRESHOLDS,
    MAX_SUBJECT_TEXT_CHARS,
    MODERATION_CATEGORIES,
    TEXT_EXCERPT_CHECKS,
    TEXT_ONLY_CATEGORIES,
    CheckOutcome,
    CheckType,
    ChildSafetyResult,
    ClassifierVerdict,
    Decision,
    FailClosedSwitches,
    HashMatch,
    HashMatchVerdict,
    MalwareResult,
    MalwareStatus,
    ModerationScores,
    ModerationThresholds,
    SafetyVerdict,
    SubjectType,
    TextSubject,
    ThresholdPair,
    fail_closed_json,
    thresholds_json,
)

CHECKED_AT = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)
DIGEST = hashlib.sha256(b"image").hexdigest()
EVENT = UUID("0199eb00-0000-7000-8000-0000000000e1")


def test_the_enumerations_carry_the_stored_values() -> None:
    assert [check.value for check in CheckType] == ["moderation", "injection", "child_safety", "malware", "likeness"]
    assert [decision.value for decision in Decision] == ["allow", "review", "block"]
    assert len(SubjectType) == 32
    assert {SubjectType.QUERY, SubjectType.MCP_INPUT, SubjectType.RENDER_UPLOAD} <= set(SubjectType)


def test_text_excerpts_are_kept_only_for_text_checks() -> None:
    assert {CheckType.MODERATION, CheckType.INJECTION, CheckType.LIKENESS} == TEXT_EXCERPT_CHECKS
    assert {CheckType.CHILD_SAFETY, CheckType.MALWARE} == CHECKS_NEVER_RELAXED_IN_PRODUCTION


def test_the_moderation_categories_are_the_thirteen_wire_keys() -> None:
    assert len(MODERATION_CATEGORIES) == len(set(MODERATION_CATEGORIES)) == 13
    assert "sexual/minors" in TEXT_ONLY_CATEGORIES
    assert set(MODERATION_CATEGORIES) > TEXT_ONLY_CATEGORIES


def test_unavailable_moderation_is_explicit_and_never_flags() -> None:
    scores = ModerationScores.unavailable("omni-moderation-2024-09-26")

    assert not scores.available
    assert not scores.flagged
    assert scores.top_category is None


def test_the_top_category_is_the_highest_score() -> None:
    scores = ModerationScores(
        flagged=True,
        scores={"violence": 0.4, "hate": 0.9},
        applied_types={"violence": ("text",)},
        model="omni-moderation-2024-09-26",
        request_id="modr-1",
    )

    assert scores.available
    assert scores.top_category == "hate"


@pytest.mark.parametrize(
    ("status", "signature"),
    [("clean", "Eicar-Signature"), ("infected", None), ("unavailable", "x"), ("infected", "x" * 201)],
)
def test_a_malware_signature_is_reported_exactly_for_infected_files(
    status: MalwareStatus, signature: str | None
) -> None:
    with pytest.raises(ValueError, match="signature"):
        MalwareResult(status, signature)


def test_an_infected_file_names_its_signature() -> None:
    assert MalwareResult("infected", "Win.Test.EICAR_HDB-1").signature == "Win.Test.EICAR_HDB-1"
    assert MalwareResult("too_large").signature is None


def test_a_child_safety_match_is_detected_from_hashes_or_the_classifier() -> None:
    match = HashMatch("saferhashv0", "ncmec", "csam", 0.0, "source-1")
    hashed = ChildSafetyResult(
        "hive", "req-1", DIGEST, HashMatchVerdict.MATCH, (match,), ClassifierVerdict.UNSCORABLE, None, None, CHECKED_AT
    )
    classified = ChildSafetyResult(
        "hive", "req-2", DIGEST, HashMatchVerdict.NO_MATCH, (), ClassifierVerdict.SUSPECTED_CSAM, 0.97, 0.1, CHECKED_AT
    )
    benign = ChildSafetyResult(
        "hive", "req-3", DIGEST, HashMatchVerdict.NO_MATCH, (), ClassifierVerdict.BENIGN, 0.01, 0.02, CHECKED_AT
    )

    assert hashed.is_match
    assert classified.is_match
    assert not benign.is_match
    assert not benign.is_unavailable


def test_an_unavailable_child_safety_scan_is_explicit() -> None:
    result = ChildSafetyResult.unavailable("hive", DIGEST, CHECKED_AT)

    assert result.is_unavailable
    assert not result.is_match
    assert result.classifier_verdict is ClassifierVerdict.UNAVAILABLE


@pytest.mark.parametrize(
    ("digest", "verdict", "matches"),
    [
        ("abc", HashMatchVerdict.NO_MATCH, ()),
        (DIGEST, HashMatchVerdict.MATCH, ()),
        (DIGEST, HashMatchVerdict.NO_MATCH, (HashMatch("md5", "ncmec", "csam", None, "s"),)),
    ],
)
def test_child_safety_results_are_consistent(
    digest: str, verdict: HashMatchVerdict, matches: tuple[HashMatch, ...]
) -> None:
    with pytest.raises(ValueError, match=r"sha256|hash"):
        ChildSafetyResult("hive", None, digest, verdict, matches, ClassifierVerdict.BENIGN, None, None, CHECKED_AT)


def test_text_subjects_are_bounded_and_untrusted_by_default() -> None:
    subject = TextSubject(SubjectType.QUERY, "Explain tides", None)

    assert subject.untrusted
    with pytest.raises(ValueError, match="at most"):
        TextSubject(SubjectType.KNOWLEDGE_CHUNK, "x" * (MAX_SUBJECT_TEXT_CHARS + 1), None)


def test_check_outcomes_reject_negative_latency() -> None:
    with pytest.raises(ValueError, match="latency"):
        CheckOutcome(CheckType.MODERATION, "openai", None, Decision.ALLOW, {}, None, None, -1)


@pytest.mark.parametrize(
    ("decision", "flags"),
    [
        (Decision.ALLOW, (True, False, False)),
        (Decision.REVIEW, (False, True, False)),
        (Decision.BLOCK, (False, False, True)),
    ],
)
def test_a_verdict_names_its_decision(decision: Decision, flags: tuple[bool, bool, bool]) -> None:
    verdict = SafetyVerdict(decision, None, None, (EVENT,))

    assert (verdict.allowed, verdict.held, verdict.blocked) == flags


def test_the_default_thresholds_cover_every_category_and_round_trip() -> None:
    document = thresholds_json(DEFAULT_MODERATION_THRESHOLDS)

    assert ModerationThresholds.model_validate_json(document) == DEFAULT_MODERATION_THRESHOLDS
    assert set(DEFAULT_MODERATION_THRESHOLDS.defaults) == set(MODERATION_CATEGORIES)
    assert all(pair.review <= pair.block for pair in DEFAULT_MODERATION_THRESHOLDS.defaults.values())


def test_subject_thresholds_override_the_defaults() -> None:
    thresholds = DEFAULT_MODERATION_THRESHOLDS

    image = thresholds.pair_for(SubjectType.IMAGE_GENERATED, "sexual")
    text = thresholds.pair_for(SubjectType.QUERY, "sexual")

    assert image.block < text.block
    assert thresholds.pair_for(SubjectType.IMAGE_GENERATED, "hate") == thresholds.defaults["hate"]


@pytest.mark.parametrize(
    "document",
    [
        '{"defaults": {"hate": {"review": 100, "block": 200}}}',
        '{"defaults": {}, "subjects": {}}',
        '{"version": 2, "defaults": {}}',
    ],
)
def test_incomplete_or_unknown_threshold_documents_are_rejected(document: str) -> None:
    with pytest.raises(ValidationError):
        ModerationThresholds.model_validate_json(document)


@pytest.mark.parametrize(("review", "block"), [(800, 400), (-1, 10), (10, 1001)])
def test_threshold_pairs_are_ordered_and_bounded(review: int, block: int) -> None:
    with pytest.raises(ValidationError):
        ThresholdPair(review=review, block=block)


def test_unknown_categories_and_subjects_are_rejected() -> None:
    defaults = DEFAULT_MODERATION_THRESHOLDS.model_dump(mode="json")["defaults"]

    with pytest.raises(ValidationError):
        ModerationThresholds.model_validate({"defaults": {**defaults, "spam": {"review": 1, "block": 2}}})
    with pytest.raises(ValidationError):
        ModerationThresholds.model_validate({"defaults": defaults, "subjects": {"tweet": {}}})


def test_fail_closed_switches_default_to_closed_and_name_relaxed_checks() -> None:
    relaxed = FailClosedSwitches(likeness=False, malware=False)

    assert DEFAULT_FAIL_CLOSED.relaxed() == frozenset()
    assert relaxed.relaxed() == {CheckType.LIKENESS, CheckType.MALWARE}
    assert relaxed.for_check(CheckType.MODERATION)
    assert FailClosedSwitches.model_validate_json(fail_closed_json(relaxed)) == relaxed
