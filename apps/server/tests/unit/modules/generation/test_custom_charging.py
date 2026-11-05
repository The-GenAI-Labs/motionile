import pytest

from motionile.modules.generation import (
    ChargingParameters,
    CustomChargingParameters,
    custom_charge_for,
    custom_estimate_credits,
)

STANDARD = ChargingParameters(
    base_credits=20,
    credits_per_second=2,
    extra_aspect_percent=40,
    cloned_voice_premium=10,
    web_search_credits=5,
    preview_credits=8,
)
CUSTOM = CustomChargingParameters(base_credits=10, credits_per_second=1, repair_percent=50)


def test_the_custom_formula_has_no_planning_cost_and_scales_with_aspects() -> None:
    assert custom_estimate_credits(STANDARD, CUSTOM, 60, 1, False, auto_repair=False) == 70
    assert custom_estimate_credits(STANDARD, CUSTOM, 60, 3, False, auto_repair=False) == 126


def test_auto_repair_adds_a_rounded_up_percentage_before_the_voice_premium() -> None:
    assert custom_estimate_credits(STANDARD, CUSTOM, 61, 1, False, auto_repair=True) == 71 + 36
    assert custom_estimate_credits(STANDARD, CUSTOM, 61, 1, True, auto_repair=True) == 71 + 36 + 10


def test_the_custom_charge_rounds_the_final_duration_up_and_never_passes_the_reservation() -> None:
    assert custom_charge_for(STANDARD, CUSTOM, 30_001, 1, False, reserved=100, auto_repair=False) == 41
    assert custom_charge_for(STANDARD, CUSTOM, 120_000, 1, False, reserved=100, auto_repair=True) == 100


def test_negative_parameters_and_durations_are_rejected() -> None:
    with pytest.raises(ValueError, match="negative"):
        CustomChargingParameters(base_credits=-1, credits_per_second=1, repair_percent=0)
    with pytest.raises(ValueError, match="negative"):
        custom_charge_for(STANDARD, CUSTOM, -1, 1, False, reserved=10, auto_repair=False)
    with pytest.raises(ValueError, match="aspect"):
        custom_estimate_credits(STANDARD, CUSTOM, 10, 0, False, auto_repair=False)
