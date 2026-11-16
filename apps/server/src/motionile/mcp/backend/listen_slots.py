from typing import Final
from uuid import UUID

from motionile.core.resources import Resources
from motionile.mcp.ports import ListenLimitReachedError
from motionile.modules.media import StreamLease, StreamSlots, TooManyStreamsError, named_stream_slots_for

LISTEN_NAMESPACE: Final = "mcp.listen_streams"
RENEWALS_PER_LEASE: Final = 3


class StreamListenLease:
    def __init__(self, lease: StreamLease, lease_seconds: float) -> None:
        self._lease = lease
        self._renew_every = lease_seconds / RENEWALS_PER_LEASE

    @property
    def renew_every_seconds(self) -> float:
        return self._renew_every

    async def renew(self) -> None:
        await self._lease.renew()

    async def release(self) -> None:
        await self._lease.release()


class StreamListenSlots:
    def __init__(self, slots: StreamSlots) -> None:
        self._slots = slots

    async def acquire(self, user_id: UUID) -> StreamListenLease:
        try:
            lease = await self._slots.acquire(user_id)
        except TooManyStreamsError:
            raise ListenLimitReachedError from None
        return StreamListenLease(lease, self._slots.lease_seconds)


def listen_slots_for(resources: Resources) -> StreamListenSlots:
    limit = resources.settings.mcp.max_listen_streams_per_user
    return StreamListenSlots(named_stream_slots_for(resources, LISTEN_NAMESPACE, limit))
