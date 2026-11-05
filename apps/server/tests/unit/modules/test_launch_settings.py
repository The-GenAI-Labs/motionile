import pytest

from motionile.modules.platform import SETTINGS
from motionile.modules.platform.registry import validate_setting

EXPECTED_DEFAULTS: dict[str, int | bool | str] = {
    "integrations.default_daily_credit_limit": 200,
    "integrations.max_daily_credit_limit": 5000,
    "integrations.max_api_keys_per_user": 10,
    "integrations.max_clients_per_user": 20,
    "onboarding.welcome_credits": 0,
    "limits.user_daily_jobs": 50,
    "limits.user_daily_credits": 2000,
    "limits.llm_daily_spend_micros_usd": 0,
    "abuse.velocity_jobs_per_hour": 30,
    "abuse.auto_limit_enabled": True,
    "abuse.auto_limit_hours": 24,
    "support.email": "",
    "legal.terms_version": "2026-11-04",
    "legal.privacy_version": "2026-11-04",
    "charging.custom_base_credits": 10,
    "charging.custom_credits_per_second": 1,
    "charging.custom_repair_percent": 50,
}
EXPECTED_RANGES = {
    "integrations.default_daily_credit_limit": (0, 100000),
    "integrations.max_daily_credit_limit": (0, 1000000),
    "integrations.max_api_keys_per_user": (1, 50),
    "integrations.max_clients_per_user": (1, 100),
    "onboarding.welcome_credits": (0, 10000),
    "limits.user_daily_jobs": (0, 10000),
    "limits.user_daily_credits": (0, 10000000),
    "limits.llm_daily_spend_micros_usd": (0, 10**12),
    "abuse.velocity_jobs_per_hour": (1, 10000),
    "abuse.auto_limit_hours": (1, 720),
    "charging.custom_base_credits": (0, 100000),
    "charging.custom_credits_per_second": (0, 10000),
    "charging.custom_repair_percent": (0, 100),
}
PUBLIC_KEYS = {
    "integrations.default_daily_credit_limit",
    "integrations.max_daily_credit_limit",
    "integrations.max_api_keys_per_user",
    "integrations.max_clients_per_user",
    "onboarding.welcome_credits",
    "support.email",
    "legal.terms_version",
    "legal.privacy_version",
    "charging.custom_base_credits",
    "charging.custom_credits_per_second",
    "charging.custom_repair_percent",
}
VERSION_KEYS = ("legal.terms_version", "legal.privacy_version")


def test_every_launch_setting_is_registered_with_its_default() -> None:
    assert set(EXPECTED_DEFAULTS) <= set(SETTINGS)
    for key, default in EXPECTED_DEFAULTS.items():
        assert SETTINGS[key].default == default
        assert validate_setting(key, default) == default
        assert SETTINGS[key].description


def test_only_user_facing_limits_prices_contacts_and_versions_are_public() -> None:
    public = {key for key in EXPECTED_DEFAULTS if SETTINGS[key].public}

    assert public == PUBLIC_KEYS


@pytest.mark.parametrize(("key", "bounds"), sorted(EXPECTED_RANGES.items()))
def test_integer_launch_settings_are_bounded_on_both_sides(key: str, bounds: tuple[int, int]) -> None:
    minimum, maximum = bounds

    assert (SETTINGS[key].schema["minimum"], SETTINGS[key].schema["maximum"]) == bounds
    assert validate_setting(key, minimum) == minimum
    assert validate_setting(key, maximum) == maximum
    with pytest.raises(ValueError, match="outside its allowed range"):
        validate_setting(key, minimum - 1)
    with pytest.raises(ValueError, match="outside its allowed range"):
        validate_setting(key, maximum + 1)
    with pytest.raises(ValueError, match="must be an integer"):
        validate_setting(key, True)


def test_the_default_daily_limit_fits_under_the_maximum_a_user_may_choose() -> None:
    default = SETTINGS["integrations.default_daily_credit_limit"].default
    maximum = SETTINGS["integrations.max_daily_credit_limit"].default

    assert isinstance(default, int)
    assert isinstance(maximum, int)
    assert default <= maximum


def test_automatic_limits_are_a_boolean_switch() -> None:
    assert SETTINGS["abuse.auto_limit_enabled"].schema == {"type": "boolean"}
    assert validate_setting("abuse.auto_limit_enabled", False) is False
    with pytest.raises(ValueError, match="wrong type"):
        validate_setting("abuse.auto_limit_enabled", 1)


@pytest.mark.parametrize("value", ["", "support@motionile.com", "grievance.officer@example.co.in"])
def test_the_support_address_accepts_an_email_or_nothing(value: str) -> None:
    assert validate_setting("support.email", value) == value


@pytest.mark.parametrize("value", ["support", "a@b", "two words@example.com", "@example.com", " ", "x" * 250 + "@a.io"])
def test_the_support_address_rejects_anything_else(value: str) -> None:
    with pytest.raises(ValueError, match=r"invalid format|too long"):
        validate_setting("support.email", value)


@pytest.mark.parametrize("key", VERSION_KEYS)
@pytest.mark.parametrize("value", ["2026-11-04", "v2", "2027.1"])
def test_legal_versions_accept_version_labels(key: str, value: str) -> None:
    assert validate_setting(key, value) == value


@pytest.mark.parametrize("key", VERSION_KEYS)
@pytest.mark.parametrize("value", ["", "-v2", "two words", "v" * 41])
def test_legal_versions_reject_labels_the_consent_record_cannot_store(key: str, value: str) -> None:
    with pytest.raises(ValueError, match=r"too short|too long|invalid format"):
        validate_setting(key, value)


def test_custom_render_pricing_sits_below_the_motionile_ai_pricing() -> None:
    pairs = (
        ("charging.custom_base_credits", "charging.base_credits"),
        ("charging.custom_credits_per_second", "charging.credits_per_second"),
    )

    for custom, standard in pairs:
        custom_default = SETTINGS[custom].default
        standard_default = SETTINGS[standard].default
        assert isinstance(custom_default, int)
        assert isinstance(standard_default, int)
        assert custom_default <= standard_default
