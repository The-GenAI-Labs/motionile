import json

import pytest

from motionile.core.config import AppEnv
from motionile.engine.safety import DEFAULT_FAIL_CLOSED, DEFAULT_MODERATION_THRESHOLDS, ModerationThresholds
from motionile.modules.platform import SETTINGS
from motionile.modules.platform.registry import check_fail_closed_for, validate_setting

EXPECTED_DEFAULTS: dict[str, int | bool | str] = {
    "safety.injection_model": "pg2-86m-int8",
    "safety.injection_threshold_milli": 900,
    "safety.review_hold_hours": 48,
    "brand.max_profiles_per_user": 10,
    "brand.max_pronunciations": 200,
    "brand.max_banned_words": 200,
    "brand.logo_max_bytes": 2097152,
    "media.enabled": True,
    "media.generation_enabled": True,
    "media.stock_enabled": True,
    "media.uploads_enabled": True,
    "media.max_requests_per_job": 8,
    "media.max_generated_images_per_job": 6,
    "media.max_clip_seconds": 8,
    "charging.generated_image_credits": 5,
}
EXPECTED_RANGES = {
    "safety.injection_threshold_milli": (500, 1000),
    "safety.review_hold_hours": (1, 720),
    "brand.max_profiles_per_user": (1, 50),
    "brand.max_pronunciations": (0, 200),
    "brand.max_banned_words": (0, 200),
    "brand.logo_max_bytes": (65536, 10485760),
    "media.max_requests_per_job": (0, 24),
    "media.max_generated_images_per_job": (0, 24),
    "media.max_clip_seconds": (1, 8),
    "charging.generated_image_credits": (0, 100000),
}
PRIVATE_KEYS = {
    "safety.thresholds",
    "safety.fail_closed",
    "safety.injection_model",
    "safety.injection_threshold_milli",
    "safety.review_hold_hours",
}


def test_every_phase_13_setting_is_registered_with_a_valid_default() -> None:
    for key, default in EXPECTED_DEFAULTS.items():
        assert SETTINGS[key].default == default, key
        assert validate_setting(key, default) == default
    for key in ("safety.thresholds", "safety.fail_closed"):
        assert validate_setting(key, SETTINGS[key].default) == SETTINGS[key].default


@pytest.mark.parametrize(("key", "bounds"), EXPECTED_RANGES.items())
def test_integer_settings_are_bounded(key: str, bounds: tuple[int, int]) -> None:
    minimum, maximum = bounds

    assert validate_setting(key, minimum) == minimum
    assert validate_setting(key, maximum) == maximum
    for value in (minimum - 1, maximum + 1):
        with pytest.raises(ValueError, match="range"):
            validate_setting(key, value)


def test_safety_settings_stay_private_and_brand_and_media_limits_are_public() -> None:
    for key in PRIVATE_KEYS:
        assert not SETTINGS[key].public, key
    for key in EXPECTED_DEFAULTS.keys() - PRIVATE_KEYS:
        assert SETTINGS[key].public, key


def test_the_default_thresholds_are_the_contract_defaults() -> None:
    stored = str(SETTINGS["safety.thresholds"].default)

    assert ModerationThresholds.model_validate_json(stored) == DEFAULT_MODERATION_THRESHOLDS
    assert json.loads(str(SETTINGS["safety.fail_closed"].default)) == DEFAULT_FAIL_CLOSED.model_dump()


@pytest.mark.parametrize(
    "value",
    ['{"defaults": {}}', "not json", '{"defaults": {"hate": {"review": 900, "block": 100}}}'],
)
def test_invalid_threshold_documents_are_refused(value: str) -> None:
    with pytest.raises(ValueError, match="moderation threshold"):
        validate_setting("safety.thresholds", value)


def test_a_threshold_document_with_a_subject_override_is_accepted() -> None:
    document = DEFAULT_MODERATION_THRESHOLDS.model_dump(mode="json")
    document["subjects"]["query"] = {"hate": {"review": 100, "block": 300}}
    value = json.dumps(document)

    assert validate_setting("safety.thresholds", value) == value


@pytest.mark.parametrize("check", ["child_safety", "malware"])
def test_production_refuses_to_relax_child_safety_or_malware_checks(check: str) -> None:
    relaxed = json.dumps({check: False})

    with pytest.raises(ValueError, match="always fail closed in production"):
        check_fail_closed_for(relaxed, AppEnv.PRODUCTION)
    check_fail_closed_for(relaxed, AppEnv.STAGING)


def test_production_may_relax_the_other_checks() -> None:
    check_fail_closed_for(json.dumps({"likeness": False, "moderation": False}), AppEnv.PRODUCTION)


def test_the_fail_closed_setting_validates_against_the_current_environment() -> None:
    assert validate_setting("safety.fail_closed", '{"malware": false}') == '{"malware": false}'
    with pytest.raises(ValueError, match="fail-closed document"):
        validate_setting("safety.fail_closed", '{"antivirus": false}')


@pytest.mark.parametrize(("value", "valid"), [("pg2-86m-int8", True), ("pg2-22m-int8", True), ("pg2-86m-fp32", False)])
def test_the_classifier_choice_is_one_of_the_shipped_models(value: str, valid: bool) -> None:
    if valid:
        assert validate_setting("safety.injection_model", value) == value
    else:
        with pytest.raises(ValueError, match="invalid format"):
            validate_setting("safety.injection_model", value)
