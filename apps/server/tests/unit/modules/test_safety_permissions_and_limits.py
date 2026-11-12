from typing import get_args

import pytest

from motionile.core.ratelimit.policies import HOUR, RateLimitScope, resolve_policies
from motionile.modules.access import (
    PERMISSION_KEYS,
    PERMISSIONS,
    BrandFontsManageDep,
    RequirePermission,
    SafetyReviewDep,
    SafetySettingsDep,
)

PHASE_13_DEPENDENCIES = (
    ("safety.review", SafetyReviewDep),
    ("safety.settings", SafetySettingsDep),
    ("brand.fonts.manage", BrandFontsManageDep),
)
PHASE_13_POLICIES = {
    "brand.write": 60,
    "brand.logo": 10,
    "brand.preview": 30,
    "media.search": 120,
    "media.upload": 20,
    "safety.review": 600,
    "fonts.manage": 60,
}


def test_the_catalog_lists_the_phase_13_permissions_once_after_the_launch_permissions() -> None:
    keys = [definition.key for definition in PERMISSIONS]

    assert keys[28:31] == [key for key, _ in PHASE_13_DEPENDENCIES]
    assert {key for key, _ in PHASE_13_DEPENDENCIES} <= PERMISSION_KEYS
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize(("permission", "dependency"), PHASE_13_DEPENDENCIES)
def test_each_phase_13_permission_has_a_dependency_alias(permission: str, dependency: object) -> None:
    requirement = get_args(dependency)[1].dependency

    assert isinstance(requirement, RequirePermission)
    assert requirement.permission == permission


@pytest.mark.parametrize(("name", "limit"), PHASE_13_POLICIES.items())
def test_each_phase_13_policy_is_an_hourly_per_user_limit_that_fails_open(name: str, limit: int) -> None:
    policy = resolve_policies({})[name]

    assert [(rule.limit, rule.window_seconds, rule.scope) for rule in policy.rules] == [
        (limit, HOUR, RateLimitScope.USER)
    ]
    assert not policy.fail_closed
