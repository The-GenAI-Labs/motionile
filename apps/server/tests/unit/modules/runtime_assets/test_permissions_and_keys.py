from typing import get_args

import pytest

from motionile.core.ids import new_id
from motionile.core.ratelimit.policies import HOUR, RateLimitScope, resolve_policies
from motionile.modules.access import PERMISSION_KEYS, PERMISSIONS, RequirePermission, RuntimeAssetsManageDep
from motionile.modules.media import runtime_asset_key, runtime_asset_prefix, runtime_asset_preview_key


def test_the_runtime_asset_permission_is_listed_once_before_the_media_usage_permission() -> None:
    keys = [definition.key for definition in PERMISSIONS]

    assert keys[-2:] == ["runtime.assets.manage", "media.usage.read"]
    assert "runtime.assets.manage" in PERMISSION_KEYS
    assert len(keys) == len(set(keys)) == 33


def test_the_dependency_alias_requires_the_runtime_asset_permission() -> None:
    requirement = get_args(RuntimeAssetsManageDep)[1].dependency

    assert isinstance(requirement, RequirePermission)
    assert requirement.permission == "runtime.assets.manage"


def test_the_write_policy_is_an_hourly_per_user_limit_that_fails_open() -> None:
    policy = resolve_policies({})["runtime_assets.manage"]

    assert [(rule.limit, rule.window_seconds, rule.scope) for rule in policy.rules] == [(60, HOUR, RateLimitScope.USER)]
    assert not policy.fail_closed


def test_runtime_asset_keys_live_under_their_own_private_root() -> None:
    asset_id = new_id()

    assert runtime_asset_prefix(asset_id) == f"runtime-assets/{asset_id}/"
    assert runtime_asset_key(asset_id, "glb") == f"runtime-assets/{asset_id}/asset.glb"
    assert runtime_asset_preview_key(asset_id, "webp") == f"runtime-assets/{asset_id}/preview.webp"
    assert not runtime_asset_key(asset_id, "json").startswith("media/")


@pytest.mark.parametrize("extension", ["", "../x", "GLB", "toolongext"])
def test_runtime_asset_keys_refuse_unsafe_extensions(extension: str) -> None:
    with pytest.raises(ValueError, match="extension"):
        runtime_asset_key(new_id(), extension)
