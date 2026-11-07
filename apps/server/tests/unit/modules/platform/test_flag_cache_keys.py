import pytest

from motionile.core.redis import RedisKeyBuilder
from motionile.modules.admin.service import ANALYTICS_CACHE_PART
from motionile.modules.platform.service import roles_key_part

KEYS = RedisKeyBuilder("mo")


@pytest.mark.parametrize(
    ("roles", "expected"),
    [
        (frozenset[str](), "none"),
        (frozenset({"user"}), "user"),
        (frozenset({"user", "super_admin"}), "super_admin+user"),
    ],
)
def test_the_evaluated_flags_key_accepts_any_set_of_roles(roles: frozenset[str], expected: str) -> None:
    key = KEYS.key("platform.flags.evaluated", "0", "anonymous", roles_key_part(roles))

    assert key == f"mo:platform.flags.evaluated:0:anonymous:{expected}"


def test_the_admin_analytics_cache_key_is_valid() -> None:
    assert KEYS.key("admin.analytics", ANALYTICS_CACHE_PART) == "mo:admin.analytics:snapshot"
