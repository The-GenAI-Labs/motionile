from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, cast
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.tasks.registry import Queue
from motionile.modules.credits import CreditsService, InsufficientCreditsError, ReserveCommand
from motionile.modules.studio import adapters, tasks
from motionile.modules.studio.adapters import LedgerCredits


def test_screening_runs_outside_the_render_queue_and_processing_on_it() -> None:
    assert tasks.screen_asset.queue == Queue.DEFAULT.value
    assert tasks.process_asset.queue == Queue.RENDER.value
    assert tasks.run_export.queue == Queue.RENDER.value
    assert tasks.fail_stalled_exports.queue == Queue.DEFAULT.value
    assert tasks.fail_stalled_assets.queue == Queue.DEFAULT.value


@dataclass
class Active:
    id: UUID
    amount: int


@dataclass
class StubCredits:
    balance: int = 10
    active: dict[tuple[str, UUID], Active] = field(default_factory=dict[tuple[str, UUID], Active])
    reserved: list[ReserveCommand] = field(default_factory=list[ReserveCommand])
    committed: list[tuple[UUID, int, str]] = field(default_factory=list[tuple[UUID, int, str]])
    locked: list[bool] = field(default_factory=list[bool])

    async def active_reservation(
        self, session: AsyncSession, user_id: UUID, ref_type: str, ref_id: UUID, *, for_update: bool = False
    ) -> Active | None:
        del session, user_id
        self.locked.append(for_update)
        return self.active.get((ref_type, ref_id))

    async def reserve(self, session: AsyncSession, command: ReserveCommand) -> Any:
        del session
        if command.amount > self.balance:
            raise InsufficientCreditsError(available=self.balance, required=command.amount)
        self.reserved.append(command)
        self.active[command.ref_type, command.ref_id] = Active(new_id(), command.amount)
        return None

    async def commit(self, session: AsyncSession, reservation_id: UUID, actual: int, key: str) -> Any:
        del session
        self.committed.append((reservation_id, actual, key))

        @dataclass
        class Result:
            charged: int

        return Result(actual)


async def test_a_swept_reservation_is_charged_late_in_one_transaction() -> None:
    stub = StubCredits()
    ledger = LedgerCredits(cast("CreditsService", stub))
    export_id = new_id()

    charged = await ledger.commit(cast("AsyncSession", object()), new_id(), "studio_export", export_id, 4)

    assert charged == 4
    assert stub.reserved[0].key == f"studio_export:{export_id}:late"
    assert stub.reserved[0].ttl is not None
    assert stub.reserved[0].ttl <= timedelta(minutes=10)
    assert stub.committed[0][1:] == (4, f"studio_export:{export_id}:commit")
    assert not any(stub.locked)


async def test_a_late_charge_the_wallet_cannot_cover_is_uncollected_and_alerted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alerts: list[tuple[str, dict[str, object]]] = []

    def record(code: str, **fields: object) -> None:
        alerts.append((code, fields))

    monkeypatch.setattr(adapters, "raise_alert", record)
    stub = StubCredits(balance=1)
    ledger = LedgerCredits(cast("CreditsService", stub))
    export_id = new_id()

    charged = await ledger.commit(cast("AsyncSession", object()), new_id(), "studio_export", export_id, 4)

    assert charged == 0
    assert stub.committed == []
    assert alerts == [
        ("studio.credits_uncollected", {"reference_type": "studio_export", "reference_id": str(export_id), "amount": 4})
    ]
