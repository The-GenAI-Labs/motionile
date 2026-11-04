from datetime import timedelta
from typing import Final
from uuid import UUID

from motionile.core.ids import new_id
from motionile.core.ratelimit.limiter import SCRIPT_PATH
from motionile.core.redis import RedisStore
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.ports import Admission, ThrottleLimits

NAMESPACE: Final = "publishing.throttle"
HOUR_MILLISECONDS: Final = 3_600_000
DAY_MILLISECONDS: Final = 86_400_000
MILLISECONDS_PER_SECOND: Final = 1_000
MIN_WAIT: Final = timedelta(seconds=1)


class RedisThrottle:
    def __init__(self, store: RedisStore) -> None:
        self._store = store
        self._script = store.client.register_script(SCRIPT_PATH.read_text(encoding="utf-8"))

    async def admit(self, platform: Platform, account_id: UUID, limits: ThrottleLimits) -> Admission:
        windows: list[tuple[str, int, int]] = [
            (self._store.keys.key(NAMESPACE, platform.value, "hour"), limits.per_hour, HOUR_MILLISECONDS)
        ]
        if limits.per_day is not None:
            windows.append((self._store.keys.key(NAMESPACE, platform.value, "day"), limits.per_day, DAY_MILLISECONDS))
        if limits.account_per_day is not None:
            windows.append(
                (
                    self._store.keys.key(NAMESPACE, platform.value, "account", account_id, "day"),
                    limits.account_per_day,
                    DAY_MILLISECONDS,
                )
            )
        arguments: list[str | int] = [new_id().hex]
        for _, limit, window in windows:
            arguments.extend([limit, window])
        raw: list[int] = await self._script(keys=[key for key, _, _ in windows], args=arguments)
        if bool(raw[0]):
            return Admission(allowed=True)
        exhausted = [int(raw[2 + index * 2]) for index in range(len(windows)) if int(raw[1 + index * 2]) == 0]
        reset_ms = max(exhausted) if exhausted else HOUR_MILLISECONDS
        return Admission(allowed=False, wait=max(timedelta(milliseconds=reset_ms), MIN_WAIT))
