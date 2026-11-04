from datetime import UTC, datetime
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis
from pydantic import SecretStr

from motionile.core.clock import FrozenClock
from motionile.core.config import AuthSettings
from motionile.core.errors import UnauthorizedError
from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.core.security.jwt import AccessTokens
from motionile.modules.integrations.tokens import McpAccessTokens

SEED = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
ISSUER = "https://api.motionile.test"


def test_api_verification_rejects_an_mcp_access_token_signed_with_the_same_key() -> None:
    clock = FrozenClock(datetime(2026, 11, 4, tzinfo=UTC))
    settings = AuthSettings(
        jwt_keys={"k1": SecretStr(SEED)}, jwt_current_kid="k1", jwt_issuer=ISSUER, api_origin=ISSUER
    )
    api = AccessTokens(settings, clock, RedisStore(FakeRedis(), RedisKeyBuilder("test")))
    mcp = McpAccessTokens(
        keys=api.keys,
        current_kid="k1",
        issuer=ISSUER,
        audience="https://mcp.motionile.test/mcp",
        lifetime_seconds=3600,
        clock=clock,
    )
    issued = mcp.issue(UUID(int=1), "client", ["videos:read"], UUID(int=2))
    with pytest.raises(UnauthorizedError) as raised:
        api.decode(issued.token)
    assert raised.value.code == "unauthenticated"
    assert mcp.decode(issued.token).grant_id == UUID(int=2)
