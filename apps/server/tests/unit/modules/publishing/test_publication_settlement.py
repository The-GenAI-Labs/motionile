from collections.abc import Mapping
from datetime import datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.publications import PublicationRig
from tests.fakes.publishing import USER
from tests.unit.modules.publishing.engine_support import create, funded_rig, started

from motionile.core.ids import new_id
from motionile.modules.integrations.hooks import HOOK_NAME
from motionile.modules.publishing import (
    PublicationSettlementHooks,
    publication_settlement_hooks,
)
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.models import PublicationTarget
from motionile.modules.publishing.providers import ProviderCallError, Stage
from motionile.modules.publishing.settlement import spent_credits

type Settled = tuple[UUID, int, bool]


class SettlementRecorder:
    def __init__(self, rig: PublicationRig) -> None:
        self.calls: list[Settled] = []
        rig.settlement.register("recorder", self.record)

    async def record(self, session: AsyncSession, publication_id: UUID, *, charged: int, released: bool) -> None:
        del session
        self.calls.append((publication_id, charged, released))


def target(*, charged: int, reserved: int, held: bool) -> PublicationTarget:
    return PublicationTarget(
        id=new_id(),
        credits_charged=charged,
        credits_reserved=reserved,
        reservation_id=new_id() if held else None,
    )


async def test_a_completed_publication_settles_with_the_charged_total() -> None:
    rig, view = await started((Platform.YOUTUBE, Platform.DEVTO), prices={Platform.YOUTUBE: 3, Platform.DEVTO: 2})
    recorder = SettlementRecorder(rig)

    await rig.pump()

    assert rig.publication(view.id).status == "completed"
    assert recorder.calls == [(view.id, 5, False)]


async def test_a_partially_failed_publication_settles_with_what_was_published() -> None:
    rig, view = await started((Platform.YOUTUBE, Platform.DEVTO), prices={Platform.YOUTUBE: 3, Platform.DEVTO: 2})
    recorder = SettlementRecorder(rig)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("bad", status_code=400))

    await rig.pump()

    assert rig.publication(view.id).status == "partially_failed"
    assert recorder.calls == [(view.id, 2, False)]


async def test_a_failed_publication_settles_as_released() -> None:
    rig, view = await started(prices={Platform.YOUTUBE: 3})
    recorder = SettlementRecorder(rig)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("token revoked", status_code=401))

    await rig.pump()

    assert rig.publication(view.id).status == "failed"
    assert recorder.calls == [(view.id, 0, True)]


async def test_a_cancelled_scheduled_publication_settles_as_released() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    rig.runtime.credits[Platform.YOUTUBE] = 4
    recorder = SettlementRecorder(rig)
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="16:9", scheduled_at=rig.clock.now() + timedelta(hours=6))
    await rig.flow.publish(USER, view.id)

    await rig.flow.cancel(USER, view.id)

    assert recorder.calls == [(view.id, 0, True)]


async def test_starting_or_scheduling_a_publication_settles_nothing() -> None:
    rig = await funded_rig((Platform.YOUTUBE,))
    rig.runtime.credits[Platform.YOUTUBE] = 4
    recorder = SettlementRecorder(rig)
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    now_view = await create(rig, job, [account], aspect="16:9")
    later_view = await create(rig, job, [account], aspect="16:9", scheduled_at=rig.clock.now() + timedelta(hours=6))

    await rig.flow.publish(USER, now_view.id)
    await rig.flow.publish(USER, later_view.id)

    assert recorder.calls == []


def test_spent_credits_counts_charges_and_credits_still_held() -> None:
    targets = [
        target(charged=3, reserved=3, held=False),
        target(charged=0, reserved=0, held=False),
        target(charged=0, reserved=4, held=True),
    ]

    assert spent_credits(targets) == 7


async def test_hooks_run_in_registration_order_and_names_are_unique() -> None:
    hooks = PublicationSettlementHooks()
    seen: list[str] = []

    async def first(session: AsyncSession, publication_id: UUID, *, charged: int, released: bool) -> None:
        del session, publication_id, charged, released
        seen.append("first")

    async def second(session: AsyncSession, publication_id: UUID, *, charged: int, released: bool) -> None:
        del session, publication_id, charged, released
        seen.append("second")

    hooks.register("first", first)
    hooks.register("second", second)
    with pytest.raises(ValueError, match="already exists"):
        hooks.register("first", second)
    await hooks.settle(AsyncSession(), new_id(), charged=1, released=False)

    assert hooks.names() == ("first", "second")
    assert seen == ["first", "second"]


def test_integrations_settles_publication_usage_through_the_shared_registry() -> None:
    assert HOOK_NAME in publication_settlement_hooks.names()


class TargetSpendRecorder:
    def __init__(self, rig: PublicationRig) -> None:
        self.requeued_calls: list[tuple[UUID, UUID, int]] = []
        self.settled_calls: list[dict[UUID, int]] = []
        rig.settlement.register_targets("recorder", self)

    async def requeued(
        self, session: AsyncSession, publication_id: UUID, target_id: UUID, *, amount: int, at: datetime
    ) -> None:
        del session, at
        self.requeued_calls.append((publication_id, target_id, amount))

    async def settled(self, session: AsyncSession, publication_id: UUID, charges: Mapping[UUID, int]) -> None:
        del session, publication_id
        self.settled_calls.append(dict(charges))


async def test_a_retried_target_is_announced_with_its_new_reservation_and_settled_per_target() -> None:
    rig, view = await started((Platform.YOUTUBE, Platform.DEVTO), prices={Platform.YOUTUBE: 3, Platform.DEVTO: 2})
    recorder = TargetSpendRecorder(rig)
    rig.script.fail_next(Stage.PUBLISH, ProviderCallError("bad", status_code=400))
    await rig.pump()
    failed = next(target.id for target in view.targets if rig.target(target.id).status == "failed")
    published = next(target.id for target in view.targets if target.id != failed)
    price = 3 if rig.target(failed).platform == Platform.YOUTUBE.value else 2

    await rig.flow.retry_target(USER, view.id, failed)
    await rig.pump()

    assert recorder.requeued_calls == [(view.id, failed, price)]
    assert recorder.settled_calls[0] == {failed: 0, published: 5 - price}
    assert recorder.settled_calls[-1] == {failed: price, published: 5 - price}
    assert rig.publication(view.id).status == "completed"


def test_integrations_counts_retried_targets_through_the_shared_registry() -> None:
    assert HOOK_NAME in publication_settlement_hooks.target_names()
