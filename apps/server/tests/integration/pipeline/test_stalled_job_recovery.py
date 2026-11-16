import asyncio
import signal
import sys
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Final
from uuid import UUID

import pytest
from sqlalchemy import text
from tests.integration.pipeline.support import PipelineEnv

from motionile.core.config import Settings
from motionile.core.tasks.app import create_task_app, open_for_deferring
from motionile.core.tasks.registry import Queue
from motionile.core.tasks.stalled import PostgresStalledJobs, RecoveryReport, ResumableTasks, StalledJobRecovery
from motionile.modules.generation import install_runner
from motionile.modules.generation.runner import registry as runner_registry
from motionile.modules.generation.stall_recovery import StalledGenerationJobs
from motionile.modules.generation.sweeper_wiring import sweeper_for
from motionile.modules.generation.sweepers import Sweeper
from motionile.modules.generation.tasks import GENERATION_MAX_ATTEMPTS, RUN_JOB_TASK, run_job

pytestmark = pytest.mark.slow

FUNDS: Final = 1_000
WORKER_SCRIPT: Final = Path(__file__).with_name("stalling_worker.py")
SERVER_ROOT: Final = Path(__file__).resolve().parents[3]
START_TIMEOUT_SECONDS: Final = 120.0
POLL_SECONDS: Final = 0.1
STALE_SECONDS: Final = 1.0
FAST_HEARTBEAT_SECONDS: Final = 0.2
SLOW_HEARTBEAT_SECONDS: Final = 600.0
THRESHOLDS: Final = {Queue.GENERATION: STALE_SECONDS}
FORGET_WORKER: Final = text("UPDATE procrastinate_jobs SET worker_id = NULL WHERE args->>'job_id' = :job")


def worker_environment(settings: Settings) -> dict[str, str]:
    process = settings.process_environment
    inherited = {"PATH": process.path, "HOME": process.home, "TMPDIR": process.tmpdir}
    return {
        **{name: value for name, value in inherited.items() if value},
        "APP_ENV": settings.app.env.value,
        "PROVIDERS_MODE": settings.app.providers_mode.value,
        "DATABASE_URL": settings.database.url,
        "REDIS_URL": settings.redis.url,
        "REDIS_KEY_PREFIX": settings.redis.key_prefix,
    }


async def wait_until(ready: Callable[[], bool]) -> None:
    for _ in range(int(START_TIMEOUT_SECONDS / POLL_SECONDS)):
        if ready():
            return
        await asyncio.sleep(POLL_SECONDS)
    pytest.fail("the worker never started the job")


async def task_row(env: PipelineEnv, job_id: UUID) -> tuple[str, int]:
    async with env.generation.database.transaction() as session:
        row = (
            await session.execute(
                text("SELECT status::text, attempts FROM procrastinate_jobs WHERE args->>'job_id' = :job"),
                {"job": str(job_id)},
            )
        ).one()
    return str(row[0]), int(row[1])


async def ledger_keys(env: PipelineEnv, job_id: UUID) -> list[str]:
    async with env.generation.database.transaction() as session:
        rows = await session.execute(
            text("SELECT idempotency_key FROM credit_ledger WHERE idempotency_key LIKE :prefix ORDER BY id"),
            {"prefix": f"job:{job_id}:%"},
        )
        return [str(row[0]) for row in rows]


def recovery(env: PipelineEnv) -> StalledJobRecovery:
    @asynccontextmanager
    async def open_sweeper() -> AsyncGenerator[Sweeper]:
        yield sweeper_for(env.resources)

    tasks = ResumableTasks()
    tasks.register(StalledGenerationJobs(open_sweeper).task(RUN_JOB_TASK, GENERATION_MAX_ATTEMPTS))
    return StalledJobRecovery(PostgresStalledJobs(env.resources.database.transaction), tasks, THRESHOLDS)


@asynccontextmanager
async def stalling_worker(settings: Settings, marker: Path, heartbeat_seconds: float) -> AsyncGenerator[None]:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(WORKER_SCRIPT),
        str(marker),
        str(heartbeat_seconds),
        env=worker_environment(settings),
        cwd=SERVER_ROOT,
    )
    try:
        await wait_until(marker.exists)
        yield
    finally:
        process.send_signal(signal.SIGKILL)
        await process.wait()
    assert process.returncode == -signal.SIGKILL


async def kill_worker_mid_stage(settings: Settings, marker: Path) -> None:
    async with stalling_worker(settings, marker, FAST_HEARTBEAT_SECONDS):
        pass


async def deferred_job(env: PipelineEnv, settings: Settings, *, attempts: int = 0) -> UUID:
    await env.fund(FUNDS)
    job_id = await env.start()
    app = create_task_app(settings)
    async with open_for_deferring(app, settings):
        await run_job.configure(lock=str(job_id)).defer_async(job_id=str(job_id))
        await app.job_manager.connector.execute_query_async(
            "UPDATE procrastinate_jobs SET attempts = %(attempts)s WHERE args->>'job_id' = %(job)s",
            attempts=attempts,
            job=str(job_id),
        )
    return job_id


async def test_a_job_whose_worker_is_killed_mid_stage_resumes_and_completes_with_one_charge(
    pipeline_env: PipelineEnv, settings: Settings, tmp_path: Path
) -> None:
    env = pipeline_env
    job_id = await deferred_job(env, settings)

    await kill_worker_mid_stage(settings, tmp_path / "started")

    assert (await env.job(job_id))["status"] == "planning"
    assert await task_row(env, job_id) == ("doing", 0)
    await asyncio.sleep(STALE_SECONDS * 2)
    assert await recovery(env).run() == RecoveryReport(resumed=1)
    assert await task_row(env, job_id) == ("todo", 1)
    assert await ledger_keys(env, job_id) == [f"job:{job_id}:reserve"]

    app = create_task_app(settings)
    install_runner(env.runner())
    try:
        async with open_for_deferring(app, settings):
            await app.run_worker_async(queues=[Queue.GENERATION.value], wait=False, install_signal_handlers=False)
    finally:
        runner_registry.clear()

    job = await env.job(job_id)
    assert job["status"] == "completed", (job["status"], job["errorCode"], job["errorMessage"])
    assert await task_row(env, job_id) == ("succeeded", 1)
    assert await ledger_keys(env, job_id) == [f"job:{job_id}:reserve", f"job:{job_id}:commit"]
    assert 0 < job["creditsCharged"] <= job["creditsReserved"]
    assert await env.generation.wallet(env.generation.primary_id) == (FUNDS - job["creditsCharged"], 0)


async def test_a_job_whose_worker_keeps_dying_is_failed_after_its_attempts_and_its_credits_released(
    pipeline_env: PipelineEnv, settings: Settings, tmp_path: Path
) -> None:
    env = pipeline_env
    job_id = await deferred_job(env, settings, attempts=GENERATION_MAX_ATTEMPTS - 1)

    await kill_worker_mid_stage(settings, tmp_path / "started")
    await asyncio.sleep(STALE_SECONDS * 2)

    assert await recovery(env).run() == RecoveryReport(exhausted=1)
    job = await env.job(job_id)
    assert (job["status"], job["errorCode"]) == ("failed", "job_stalled")
    assert await task_row(env, job_id) == ("failed", GENERATION_MAX_ATTEMPTS)
    assert await ledger_keys(env, job_id) == [f"job:{job_id}:reserve", f"job:{job_id}:release"]
    assert await env.generation.wallet(env.generation.primary_id) == (FUNDS, 0)


@pytest.mark.parametrize("pruned", [False, True])
async def test_a_slow_but_alive_worker_is_never_retried_even_when_its_heartbeat_is_stale_or_pruned(
    pipeline_env: PipelineEnv, settings: Settings, tmp_path: Path, pruned: bool
) -> None:
    env = pipeline_env
    job_id = await deferred_job(env, settings, attempts=GENERATION_MAX_ATTEMPTS - 1)

    async with stalling_worker(settings, tmp_path / "started", SLOW_HEARTBEAT_SECONDS):
        await asyncio.sleep(STALE_SECONDS * 2)
        if pruned:
            async with env.generation.database.transaction() as session:
                await session.execute(FORGET_WORKER, {"job": str(job_id)})

        assert await recovery(env).run() == RecoveryReport(skipped=1)

        assert await task_row(env, job_id) == ("doing", GENERATION_MAX_ATTEMPTS - 1)
        job = await env.job(job_id)
        assert (job["status"], job["errorCode"]) == ("planning", None)
        assert await ledger_keys(env, job_id) == [f"job:{job_id}:reserve"]


async def test_a_pruned_worker_that_died_is_recovered_once_its_start_is_old_enough(
    pipeline_env: PipelineEnv, settings: Settings, tmp_path: Path
) -> None:
    env = pipeline_env
    job_id = await deferred_job(env, settings)

    await kill_worker_mid_stage(settings, tmp_path / "started")
    async with env.generation.database.transaction() as session:
        await session.execute(FORGET_WORKER, {"job": str(job_id)})
    await asyncio.sleep(STALE_SECONDS * 2)

    assert await recovery(env).run() == RecoveryReport(resumed=1)
    assert await task_row(env, job_id) == ("todo", 1)


async def test_two_recovery_runs_at_once_retry_a_dead_job_exactly_once(
    pipeline_env: PipelineEnv, settings: Settings, tmp_path: Path
) -> None:
    env = pipeline_env
    job_id = await deferred_job(env, settings)
    await kill_worker_mid_stage(settings, tmp_path / "started")
    await asyncio.sleep(STALE_SECONDS * 2)

    reports = await asyncio.gather(recovery(env).run(), recovery(env).run(), recovery(env).run())

    assert sum(report.resumed for report in reports) == 1
    assert sum(report.raced for report in reports) == 0
    assert await task_row(env, job_id) == ("todo", 1)
    assert await ledger_keys(env, job_id) == [f"job:{job_id}:reserve"]
