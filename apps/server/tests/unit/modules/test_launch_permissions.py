from typing import get_args

import pytest

from motionile.modules.access import (
    PERMISSION_KEYS,
    PERMISSIONS,
    IntegrationsManageDep,
    ModerationManageDep,
    RequirePermission,
    SupportReadDep,
)

LAUNCH_DEPENDENCIES = (
    ("moderation.manage", ModerationManageDep),
    ("support.read", SupportReadDep),
    ("integrations.manage", IntegrationsManageDep),
)


def test_the_catalog_lists_every_launch_permission_once() -> None:
    keys = [definition.key for definition in PERMISSIONS]

    assert {key for key, _ in LAUNCH_DEPENDENCIES} <= PERMISSION_KEYS
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize(("permission", "dependency"), LAUNCH_DEPENDENCIES)
def test_each_launch_permission_has_a_dependency_alias(permission: str, dependency: object) -> None:
    marker = get_args(dependency)[1]
    requirement = marker.dependency

    assert isinstance(requirement, RequirePermission)
    assert requirement.permission == permission
