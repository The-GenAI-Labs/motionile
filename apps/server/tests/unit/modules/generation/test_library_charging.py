from typing import cast
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.generation import FakeSettingsReader

from motionile.core.config import AppEnv, RenderSettings
from motionile.engine.ai.ports import RuntimeAssetEntry
from motionile.engine.ai.scenes.versions import JobWeight
from motionile.modules.generation import (
    ChargingParameters,
    CustomChargingParameters,
    custom_charge_for,
    custom_estimate_credits,
    estimate_credits,
)
from motionile.modules.generation.library_policy import (
    CuratedAssetCatalog,
    RenderCaps,
    curated_slugs,
    library_policy,
)
from motionile.modules.generation.runtime_settings import RuntimeSettings
from motionile.modules.platform import SETTINGS
from motionile.modules.platform.registry import runtime_one_two_default_for, validate_setting
from motionile.modules.runtime_assets import RuntimeAssetCatalogEntry

SESSION = cast("AsyncSession", object())
BASE = ChargingParameters(
    base_credits=20,
    credits_per_second=2,
    extra_aspect_percent=40,
    cloned_voice_premium=10,
    web_search_credits=5,
    preview_credits=8,
    generated_image_credits=5,
)
CUSTOM = CustomChargingParameters(base_credits=10, credits_per_second=1, repair_percent=50)
SURCHARGED = ChargingParameters(
    base_credits=20,
    credits_per_second=2,
    extra_aspect_percent=40,
    cloned_voice_premium=10,
    web_search_credits=5,
    preview_credits=8,
    library_weight_percent=10,
)
HEAVY = JobWeight(total=14, scenes=4)
LIGHT = JobWeight(total=4, scenes=4)


@pytest.mark.parametrize("seconds", [0, 1, 30, 61, 120])
@pytest.mark.parametrize("aspects", [1, 2, 3])
@pytest.mark.parametrize("weight", [None, LIGHT, HEAVY, JobWeight(total=0, scenes=0)])
def test_a_zero_percent_leaves_every_price_unchanged(seconds: int, aspects: int, weight: JobWeight | None) -> None:
    assert estimate_credits(BASE, seconds, aspects, True, weight=weight) == estimate_credits(
        BASE, seconds, aspects, True
    )
    assert custom_estimate_credits(BASE, CUSTOM, seconds, aspects, False, auto_repair=True, weight=weight) == (
        custom_estimate_credits(BASE, CUSTOM, seconds, aspects, False, auto_repair=True)
    )


def test_the_surcharge_counts_weight_units_above_one_averaged_over_the_scenes() -> None:
    plain = estimate_credits(SURCHARGED, 60, 1, False)

    assert plain == 140
    assert estimate_credits(SURCHARGED, 60, 1, False, weight=LIGHT) == 140
    assert estimate_credits(SURCHARGED, 60, 1, False, weight=HEAVY) == 175
    assert estimate_credits(SURCHARGED, 60, 2, False, weight=HEAVY) == 245


def test_the_surcharge_rounds_up_once_and_comes_before_the_flat_premiums() -> None:
    weight = JobWeight(total=4, scenes=3)

    assert estimate_credits(SURCHARGED, 1, 1, True, weight=weight) == 23 + 10
    assert custom_estimate_credits(SURCHARGED, CUSTOM, 60, 1, False, auto_repair=False, weight=HEAVY) == 88
    assert custom_estimate_credits(SURCHARGED, CUSTOM, 60, 1, False, auto_repair=True, weight=HEAVY) == 88 + 44


def test_a_preview_is_never_surcharged() -> None:
    assert estimate_credits(SURCHARGED, 60, 3, False, preview=True, weight=HEAVY) == 8


def test_the_weighted_charge_never_passes_the_reservation() -> None:
    assert custom_charge_for(SURCHARGED, CUSTOM, 60_000, 1, False, reserved=80, auto_repair=False, weight=HEAVY) == 80
    assert custom_charge_for(SURCHARGED, CUSTOM, 60_000, 1, False, reserved=200, auto_repair=False, weight=HEAVY) == 88


def test_a_negative_library_percent_is_rejected() -> None:
    with pytest.raises(ValueError, match="negative"):
        ChargingParameters(
            base_credits=1,
            credits_per_second=1,
            extra_aspect_percent=0,
            cloned_voice_premium=0,
            web_search_credits=0,
            preview_credits=0,
            library_weight_percent=-1,
        )


def test_the_runtime_library_settings_are_registered_with_bounded_defaults() -> None:
    expected = {
        "render.max_libraries_per_scene": (3, 0, 10, False),
        "render.max_job_weight": (60, 1, 1000, False),
        "charging.library_weight_percent": (0, 0, 100, True),
    }
    for key, (default, minimum, maximum, public) in expected.items():
        definition = SETTINGS[key]
        assert definition.default == default, key
        assert definition.public is public, key
        assert validate_setting(key, minimum) == minimum
        assert validate_setting(key, maximum) == maximum
        for outside in (minimum - 1, maximum + 1):
            with pytest.raises(ValueError, match="range"):
                validate_setting(key, outside)
    switch = SETTINGS["render.runtime_1_2_enabled"]
    assert switch.schema == {"type": "boolean"}
    assert switch.public is False
    assert validate_setting("render.runtime_1_2_enabled", False) is False


@pytest.mark.parametrize(
    ("environment", "enabled"),
    [(AppEnv.LOCAL, True), (AppEnv.CI, True), (AppEnv.STAGING, False), (AppEnv.PRODUCTION, False)],
)
def test_runtime_one_two_is_on_by_default_only_in_local_and_ci(environment: AppEnv, enabled: bool) -> None:
    assert runtime_one_two_default_for(environment) is enabled


async def test_the_library_policy_caps_the_per_scene_limit_with_the_render_setting() -> None:
    reader = FakeSettingsReader(**{"render.max_libraries_per_scene": 5, "render.max_job_weight": 40})
    caps = RenderCaps(max_libraries_per_scene=2, max_library_bytes=1_000)

    policy = await library_policy(reader, SESSION, caps)

    assert policy.budgets.max_libraries_per_scene == 2
    assert policy.budgets.max_job_weight == 40
    assert policy.budgets.max_library_bytes == 1_000
    assert policy.enabled is SETTINGS["render.runtime_1_2_enabled"].default


async def test_the_library_policy_follows_the_switch_and_the_runtime_settings_read_the_surcharge() -> None:
    reader = FakeSettingsReader(**{"render.runtime_1_2_enabled": False, "charging.library_weight_percent": 7})
    runtime = RuntimeSettings(reader)

    policy = await runtime.library_policy(SESSION, RenderCaps.from_settings(RenderSettings()))

    assert policy.enabled is False
    assert policy.budgets.max_libraries_per_scene == 3
    assert (await runtime.charging(SESSION)).library_weight_percent == 7


class StaticModuleCatalog:
    async def enabled(self, limit: int = 200) -> tuple[RuntimeAssetCatalogEntry, ...]:
        del limit
        return (
            RuntimeAssetCatalogEntry(
                id=uuid4(),
                slug="icon-check",
                kind="lottie",
                tags=("check",),
                description="A check.",
                licence="CC0-1.0",
            ),
        )


async def test_the_curated_catalog_adapter_keeps_only_the_public_fields() -> None:
    adapter = CuratedAssetCatalog(StaticModuleCatalog())

    assert list(await adapter.enabled()) == [
        RuntimeAssetEntry("icon-check", "lottie", ("check",), "A check.", "CC0-1.0")
    ]
    assert await curated_slugs(adapter) == frozenset({"icon-check"})
    assert await curated_slugs(None) is None
