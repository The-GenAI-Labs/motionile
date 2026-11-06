from uuid import UUID

import pytest

from motionile.core.ids import new_id
from motionile.engine.safety import (
    DEFAULT_FAIL_CLOSED,
    DEFAULT_MODERATION_THRESHOLDS,
    UNAVAILABLE_REASON,
    CheckType,
    Decision,
    SafetyVerdict,
    fail_closed_json,
)
from motionile.modules.safety import (
    ContentBlockedError,
    ContentHeldError,
    ImageUploadsUnavailableError,
    MalwareDetectedError,
    SafetyUnavailableError,
    UploadTooLargeToScanError,
    raise_for_verdict,
    verdict_error,
)
from motionile.modules.safety.thresholds import (
    CATEGORY_POLICIES,
    RuntimePolicySource,
    SafetyPolicy,
    category_policy,
    parse_injection_model,
    parse_integer,
    parse_switches,
    parse_thresholds,
)


def verdict(
    decision: Decision, reason: str | None = None, policy: str | None = None, review: UUID | None = None
) -> SafetyVerdict:
    return SafetyVerdict(decision=decision, reason_code=reason, policy_code=policy, review_id=review)


def test_production_never_relaxes_child_safety_or_malware() -> None:
    relaxed = DEFAULT_FAIL_CLOSED.model_copy(update={"child_safety": False, "malware": False, "moderation": False})

    production = SafetyPolicy(switches=relaxed, production=True)
    staging = SafetyPolicy(switches=relaxed)
    master_off = SafetyPolicy(fail_closed_master=False)

    assert production.fail_closed(CheckType.CHILD_SAFETY)
    assert production.fail_closed(CheckType.MALWARE)
    assert not production.fail_closed(CheckType.MODERATION)
    assert not staging.fail_closed(CheckType.CHILD_SAFETY)
    assert not master_off.fail_closed(CheckType.INJECTION)
    assert production.locked_checks() == {CheckType.CHILD_SAFETY, CheckType.MALWARE}
    assert staging.locked_checks() == frozenset()


def test_invalid_runtime_values_fall_back_to_the_safe_defaults() -> None:
    assert parse_thresholds("{not json") == DEFAULT_MODERATION_THRESHOLDS
    assert parse_thresholds(None) == DEFAULT_MODERATION_THRESHOLDS
    assert parse_switches('{"moderation": "maybe"}') == DEFAULT_FAIL_CLOSED
    assert parse_injection_model("pg2-22m-int8") == "pg2-22m-int8"
    assert parse_injection_model("other") == "pg2-86m-int8"
    assert parse_integer(True, 900) == 900
    assert parse_integer(950, 900) == 950


async def test_the_runtime_source_reads_every_key() -> None:
    values: dict[str, object] = {
        "safety.thresholds": DEFAULT_MODERATION_THRESHOLDS.model_dump_json(),
        "safety.fail_closed": fail_closed_json(DEFAULT_FAIL_CLOSED.model_copy(update={"likeness": False})),
        "safety.injection_model": "pg2-22m-int8",
        "safety.injection_threshold_milli": 920,
        "safety.review_hold_hours": 24,
    }
    read_keys: list[str] = []

    async def read(key: str) -> object:
        read_keys.append(key)
        return values[key]

    policy = await RuntimePolicySource(read, fail_closed_master=True, production=False).policy()

    assert sorted(read_keys) == sorted(values)
    assert policy.injection_model == "pg2-22m-int8"
    assert policy.injection_threshold_milli == 920
    assert policy.review_hold_hours == 24
    assert not policy.fail_closed(CheckType.LIKENESS)


def test_every_category_maps_to_a_policy_message() -> None:
    assert len(CATEGORY_POLICIES) == 13
    assert category_policy("sexual") is not None
    assert category_policy(None) is None
    assert category_policy("future") is None


@pytest.mark.parametrize(
    ("value", "error"),
    [
        (verdict(Decision.BLOCK, "upload_malware_detected"), MalwareDetectedError),
        (verdict(Decision.BLOCK, "upload_too_large_to_scan"), UploadTooLargeToScanError),
        (verdict(Decision.BLOCK, "image_uploads_unavailable"), ImageUploadsUnavailableError),
        (verdict(Decision.BLOCK, UNAVAILABLE_REASON), SafetyUnavailableError),
        (verdict(Decision.REVIEW, UNAVAILABLE_REASON, review=new_id()), ContentHeldError),
        (verdict(Decision.REVIEW, "moderation_hate", "policy_harassment"), ContentHeldError),
        (verdict(Decision.BLOCK, "moderation_hate", "policy_harassment"), ContentBlockedError),
        (verdict(Decision.BLOCK, "child_safety_match", "policy_abuse"), ContentBlockedError),
    ],
)
def test_verdicts_map_to_stable_problem_codes(value: SafetyVerdict, error: type[Exception]) -> None:
    assert isinstance(verdict_error(value), error)
    with pytest.raises(error):
        raise_for_verdict(value)


def test_allowed_verdicts_raise_nothing() -> None:
    assert verdict_error(verdict(Decision.ALLOW)) is None
    raise_for_verdict(verdict(Decision.ALLOW))


def test_policy_blocks_carry_the_policy_code_and_message_and_child_safety_reveals_nothing() -> None:
    blocked = verdict_error(verdict(Decision.BLOCK, "moderation_hate", "policy_harassment"))
    child = verdict_error(verdict(Decision.BLOCK, "child_safety_match", "policy_abuse"))
    held = verdict_error(verdict(Decision.REVIEW, "moderation_hate", review=UUID(int=7)))

    assert blocked is not None
    assert blocked.code == "policy_harassment"
    assert blocked.extensions == {"reason": "moderation_hate"}
    assert "real person or group" in str(blocked.detail)
    assert child is not None
    assert child.code == "content_blocked"
    assert child.extensions == {}
    assert held is not None
    assert held.extensions == {"reviewId": str(UUID(int=7))}
