import asyncio
import threading
import time
from collections.abc import Callable

import pytest
from tests.unit.modules.skills.user_support import CONTEXT, USER, UserHarness, draft, make_user_harness

from motionile.core.errors import ServiceUnavailableError, ValidationAppError
from motionile.modules.skills.exceptions import SkillValidationBusyError, SkillValidationTimeoutError
from motionile.modules.skills.validation_gate import ValidationGate


class Probe:
    def __init__(self, hold_seconds: float) -> None:
        self.hold_seconds = hold_seconds
        self.threads: set[int] = set()
        self.running = 0
        self.peak = 0
        self.finished = 0
        self._lock = threading.Lock()

    def work(self) -> str:
        with self._lock:
            self.running += 1
            self.peak = max(self.peak, self.running)
            self.threads.add(threading.get_ident())
        time.sleep(self.hold_seconds)
        with self._lock:
            self.running -= 1
            self.finished += 1
        return "done"


async def test_work_runs_off_the_event_loop_thread_and_the_loop_keeps_ticking() -> None:
    gate = ValidationGate(slots=1, timeout_seconds=5)
    probe = Probe(0.3)
    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.02)
            ticks += 1

    task = asyncio.create_task(ticker())
    result = await gate.run(probe.work)
    task.cancel()

    assert result == "done"
    assert threading.get_ident() not in probe.threads
    assert ticks >= 5


async def test_concurrent_validations_never_exceed_the_slot_count() -> None:
    gate = ValidationGate(slots=2, timeout_seconds=5)
    probe = Probe(0.1)

    results = await asyncio.gather(*(gate.run(probe.work) for _ in range(6)))

    assert results == ["done"] * 6
    assert probe.peak == 2


async def test_a_validation_that_overruns_is_reported_and_keeps_its_slot_until_it_ends() -> None:
    gate = ValidationGate(slots=1, timeout_seconds=0.1)
    slow = Probe(0.6)

    with pytest.raises(SkillValidationTimeoutError) as timeout:
        await gate.run(slow.work)

    assert isinstance(timeout.value, ValidationAppError)
    assert timeout.value.code == "skill_validation_timeout"
    quick = Probe(0)
    with pytest.raises(SkillValidationBusyError):
        await gate.run(quick.work)
    await asyncio.sleep(0.7)
    assert slow.finished == 1
    assert await gate.run(quick.work) == "done"
    assert slow.peak == 1


async def test_a_full_gate_answers_busy_with_a_503_problem() -> None:
    gate = ValidationGate(slots=1, timeout_seconds=0.15)
    holder = Probe(0.5)
    waiting = Probe(0)

    first = asyncio.create_task(gate.run(holder.work))
    await asyncio.sleep(0.02)
    with pytest.raises(SkillValidationBusyError) as busy:
        await gate.run(waiting.work)
    with pytest.raises(SkillValidationTimeoutError):
        await first

    assert isinstance(busy.value, ServiceUnavailableError)
    assert busy.value.code == "skill_validation_busy"
    assert waiting.finished == 0


async def test_an_error_in_the_work_reaches_the_caller_and_frees_the_slot() -> None:
    gate = ValidationGate(slots=1, timeout_seconds=2)

    def explode() -> str:
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        await gate.run(explode)
    assert await gate.run(Probe(0).work) == "done"


class CountingGate(ValidationGate):
    def __init__(self) -> None:
        super().__init__(slots=1, timeout_seconds=5)
        self.runs = 0

    async def run[ResultT](self, work: Callable[[], ResultT]) -> ResultT:
        self.runs += 1
        return await super().run(work)


async def test_the_service_validates_drafts_and_creates_skills_through_the_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gate = CountingGate()
    harness: UserHarness = make_user_harness(monkeypatch, gate=gate)

    report = await harness.service.validate_draft(draft())
    created = await harness.service.create(USER, draft(), CONTEXT)

    assert report.valid
    assert created.slug == "my-skill"
    assert gate.runs == 2
