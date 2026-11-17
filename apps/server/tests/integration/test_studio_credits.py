import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.storage import InMemoryStorage
from tests.fakes.studio import FakeAdmission, FakeScreen, FakeUrls, Ids, StaticStudioSettings, chunks_of
from tests.integration.credit_support import CreditsEnv, create_users, new_clock, purge_credit_data

from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.engine.ai.studio import AgentTurnRequest, AgentTurnResult
from motionile.engine.ffmpeg import FfmpegTools
from motionile.engine.provenance import AiDisclosure
from motionile.engine.studio import AssetCatalog
from motionile.modules.credits import CreditRef, CreditReservation, CreditsService, GrantCommand
from motionile.modules.integrations import ApiKey, IntegrationUsage
from motionile.modules.integrations.ports import UsageReservation
from motionile.modules.integrations.repository import SqlIntegrationsRepository
from motionile.modules.media import StreamLease, studio_original_key
from motionile.modules.studio import pipeline
from motionile.modules.studio.adapters import IntegrationsSettlement, LedgerCredits
from motionile.modules.studio.agent_service import StudioAgentService
from motionile.modules.studio.domain import AGENT_TURN_REFERENCE, EXPORT_REFERENCE, ExportStatus
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.exceptions import StudioExportInProgressError
from motionile.modules.studio.export_service import ExportRequestContext, StudioExportService, finish_export
from motionile.modules.studio.models import StudioAsset
from motionile.modules.studio.pipeline import ExportRunner, SignedVideo, WorkerConfig
from motionile.modules.studio.ports import StudioDeps
from motionile.modules.studio.repository import SqlStudioRepository
from motionile.modules.studio.schemas import (
    AgentTurnCreateRequest,
    ExportCreateRequest,
    ProjectCreateRequest,
    RevisionCreateRequest,
)
from motionile.modules.studio.service import StudioService
from motionile.modules.studio.streams import RUNNING_TURNS, stream_turn
from motionile.modules.studio.tasks import recover_export_with

STUDIO_TABLES = "studio_exports, studio_assets, studio_revisions, studio_projects"
FUNDS = 1_000


class SilentEvents(StudioEvents):
    def __init__(self) -> None:
        pass

    async def export_changed(self, export_id: UUID, status: str, progress: int, error_code: str | None) -> None:
        del export_id, status, progress, error_code

    async def asset_changed(self, project_id: UUID, asset_id: UUID, status: str) -> None:
        del project_id, asset_id, status


class NoQueue:
    def defer(self, session: AsyncSession, export_id: UUID) -> None:
        del session, export_id


@dataclass
class StudioEnv:
    credits: CreditsEnv
    service: StudioService
    exports: StudioExportService
    storage: InMemoryStorage

    @property
    def user(self) -> UUID:
        return self.credits.users[0]

    @property
    def resources(self) -> Resources:
        return self.credits.resources


@pytest.fixture
async def env(resources: Resources) -> AsyncIterator[StudioEnv]:
    clock = new_clock()
    resources.clock = clock
    users = await create_users(resources.database, 1)
    ledger = CreditsService(clock, resources.settings.billing)
    storage = InMemoryStorage()
    deps = StudioDeps(
        transaction=resources.database.transaction,
        store_factory=SqlStudioRepository,
        settings=StaticStudioSettings(),
        clock=clock,
        storage=storage,
        urls=FakeUrls(),
        url_ttl=timedelta(minutes=15),
        screen=FakeScreen(),
        credits=LedgerCredits(ledger),
        admission=FakeAdmission(),
        settlement=IntegrationsSettlement(resources),
        new_id=Ids(),
    )
    service = StudioService(deps)
    credits_env = CreditsEnv(resources=resources, clock=clock, service=ledger, users=users)
    await credits_env.run(
        lambda session: ledger.grant(
            session,
            GrantCommand(
                user_id=users[0],
                amount=FUNDS,
                source="purchase",
                key=f"studio-test:{users[0]}",
                expires_at=None,
                ref=CreditRef("payment", new_id()),
            ),
        )
    )
    yield StudioEnv(credits_env, service, StudioExportService(service, NoQueue(), SilentEvents()), storage)
    async with resources.database.transaction() as session:
        await session.execute(text(f"TRUNCATE {STUDIO_TABLES}"))
        await session.execute(text("DELETE FROM integration_usage WHERE user_id = :user"), {"user": users[0]})
        await session.execute(text("DELETE FROM api_keys WHERE user_id = :user"), {"user": users[0]})
    await purge_credit_data(resources.database, users)


async def project_with_clip(env: StudioEnv) -> UUID:
    project = await env.service.create_project(env.user, ProjectCreateRequest(name="Ledger film"))
    asset = StudioAsset(
        id=new_id(),
        project_id=project.id,
        user_id=env.user,
        source="upload",
        kind="video",
        status="ready",
        label="clip.mp4",
        original_extension="mp4",
        original_size_bytes=10,
        duration_ms=20_000,
        width=1280,
        height=720,
        has_audio=False,
        proxy_extension="mp4",
        thumbnail_count=0,
        transcript_status="none",
        screened_at=env.credits.clock.now(),
        processed_at=env.credits.clock.now(),
    )
    async with env.resources.database.transaction() as session:
        await SqlStudioRepository(session).add(asset)
    await env.storage.put(
        studio_original_key(env.user, project.id, asset.id, "mp4"), chunks_of(b"video"), content_type="video/mp4"
    )
    clip = {"assetId": str(asset.id), "kind": "video", "startMs": 0, "durationMs": 10_000}
    request = RevisionCreateRequest.model_validate(
        {"baseVersion": 1, "ops": [{"op": "add_clip", "trackId": project.document.tracks[0].id, "clip": clip}]}
    )
    await env.service.apply_revision(env.user, project.id, request)
    return project.id


async def api_key(env: StudioEnv) -> UUID:
    key = ApiKey(
        id=new_id(),
        user_id=env.user,
        name="studio",
        prefix=f"mtl_{new_id().hex[:8]}",
        key_hash=new_id().bytes * 2,
        scopes=["studio:write"],
    )
    async with env.resources.database.transaction() as session:
        session.add(key)
    return key.id


def recording_usage(env: StudioEnv, key_id: UUID) -> Any:
    async def hook(session: AsyncSession, reference_id: UUID, amount: int) -> None:
        await SqlIntegrationsRepository(session).reserve_usage(
            UsageReservation(
                user_id=env.user,
                grant_id=None,
                api_key_id=key_id,
                tool="export_studio_project",
                reference_type=EXPORT_REFERENCE,
                reference_id=reference_id,
                credits=amount,
                now=env.credits.clock.now(),
            )
        )

    return hook


async def reservation_status(env: StudioEnv, ref_type: str, ref_id: UUID) -> list[str]:
    async with env.resources.database.transaction() as session:
        rows = await session.scalars(
            select(CreditReservation.status).where(
                CreditReservation.ref_type == ref_type, CreditReservation.ref_id == ref_id
            )
        )
        return list(rows)


async def usage_status(env: StudioEnv, export_id: UUID) -> tuple[str, int | None]:
    async with env.resources.database.transaction() as session:
        row = (
            await session.execute(
                select(IntegrationUsage.status, IntegrationUsage.charged).where(
                    IntegrationUsage.reference_id == export_id
                )
            )
        ).one()
        return str(row[0]), row[1]


async def assert_ledger_clean(env: StudioEnv) -> None:
    assert await env.credits.run(env.credits.service.check_integrity) == []


async def test_an_export_and_an_agent_turn_keep_the_ledger_invariant(env: StudioEnv) -> None:
    project_id = await project_with_clip(env)
    view = await env.exports.create(env.user, project_id, ExportCreateRequest())
    async with env.resources.database.transaction() as session:
        export = await SqlStudioRepository(session).export_for_task(view.id, lock=True)
        assert export is not None
        export.status = ExportStatus.STORING.value
        export.checkpoint = "stored"
        await session.flush()
        await finish_export(env.service, session, export, ExportStatus.COMPLETED, error_code=None, message=None)
    turn_id = new_id()
    async with env.resources.database.transaction() as session:
        await env.service.deps.credits.reserve(
            session, env.user, 2, AGENT_TURN_REFERENCE, turn_id, timedelta(minutes=30)
        )
    async with env.resources.database.transaction() as session:
        await env.service.deps.credits.release(session, env.user, AGENT_TURN_REFERENCE, turn_id)

    assert await reservation_status(env, EXPORT_REFERENCE, view.id) == ["committed"]
    assert await reservation_status(env, AGENT_TURN_REFERENCE, turn_id) == ["released"]
    await assert_ledger_clean(env)


async def test_concurrent_exports_of_one_project_reserve_once(env: StudioEnv) -> None:
    project_id = await project_with_clip(env)

    results = await asyncio.gather(
        *(env.exports.create(env.user, project_id, ExportCreateRequest()) for _ in range(4)),
        return_exceptions=True,
    )

    created = [result for result in results if not isinstance(result, BaseException)]
    refused = [result for result in results if isinstance(result, StudioExportInProgressError)]
    assert len(created) == 1
    assert len(refused) == 3
    async with env.resources.database.transaction() as session:
        count = await session.scalar(
            text("SELECT count(*) FROM credit_reservations WHERE ref_type = :ref AND user_id = :user"),
            {"ref": EXPORT_REFERENCE, "user": env.user},
        )
    assert count == 1
    await assert_ledger_clean(env)


async def test_the_recovery_give_up_releases_and_settles_the_spend(env: StudioEnv) -> None:
    project_id = await project_with_clip(env)
    key_id = await api_key(env)
    view = await env.exports.create(
        env.user, project_id, ExportCreateRequest(), ExportRequestContext(on_reserved=recording_usage(env, key_id))
    )
    async with env.resources.database.transaction() as session:
        await SqlStudioRepository(session).save_export(view.id, {"status": ExportStatus.ENCODING.value})

    await recover_export_with(env.resources, view.id, True)

    assert await reservation_status(env, EXPORT_REFERENCE, view.id) == ["released"]
    assert await usage_status(env, view.id) == ("released", None)
    await assert_ledger_clean(env)


class FailingSigner:
    async def sign(self, source: Path, target: Path, disclosure: AiDisclosure) -> SignedVideo:
        del source, target, disclosure
        raise RuntimeError("the signing key is unreachable")

    async def sign_poster(self, source: Path, target: Path, disclosure: AiDisclosure) -> None:
        del source, target, disclosure


async def no_fonts(directory: Path) -> Path:
    await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
    return directory


async def test_a_provenance_failure_releases_and_settles(
    env: StudioEnv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def encode(tools: FfmpegTools, compiled: Any, directory: Path, *, timeout_seconds: float) -> None:
        del tools, directory, timeout_seconds
        await asyncio.to_thread(Path(compiled.arguments[-1]).write_bytes, b"encoded")

    monkeypatch.setattr(pipeline, "run_export", encode)
    project_id = await project_with_clip(env)
    key_id = await api_key(env)
    view = await env.exports.create(
        env.user, project_id, ExportCreateRequest(), ExportRequestContext(on_reserved=recording_usage(env, key_id))
    )
    runner = ExportRunner(
        env.service,
        SilentEvents(),
        WorkerConfig(FfmpegTools(), tmp_path, 30.0, 60.0),
        signer=FailingSigner(),
        fonts=no_fonts,
    )

    await runner.run(view.id)

    finished = await env.exports.get(env.user, view.id)
    assert finished.status is ExportStatus.FAILED
    assert finished.error_code == "provenance_failed"
    assert await reservation_status(env, EXPORT_REFERENCE, view.id) == ["released"]
    assert await usage_status(env, view.id) == ("released", None)
    await assert_ledger_clean(env)


@pytest.mark.parametrize(
    ("target", "expected"),
    [(ExportStatus.COMPLETED, "committed"), (ExportStatus.FAILED, "released"), (ExportStatus.CANCELLED, "released")],
)
async def test_the_mcp_spend_is_settled_with_the_export(env: StudioEnv, target: ExportStatus, expected: str) -> None:
    project_id = await project_with_clip(env)
    key_id = await api_key(env)
    view = await env.exports.create(
        env.user, project_id, ExportCreateRequest(), ExportRequestContext(on_reserved=recording_usage(env, key_id))
    )
    async with env.resources.database.transaction() as session:
        store = SqlStudioRepository(session)
        export = await store.export_for_task(view.id, lock=True)
        assert export is not None
        if target is ExportStatus.COMPLETED:
            export = await store.save_export(view.id, {"status": ExportStatus.STORING.value, "checkpoint": "stored"})
            assert export is not None
        await finish_export(
            env.service,
            session,
            export,
            target,
            error_code="studio_export_stalled" if target is ExportStatus.FAILED else None,
            message=None,
        )

    status, charged = await usage_status(env, view.id)
    assert status == expected
    assert (charged is not None) == (expected == "committed")
    await assert_ledger_clean(env)


class SlowRunner:
    def __init__(self) -> None:
        self.release = asyncio.Event()

    async def run(self, request: AgentTurnRequest, assets: AssetCatalog) -> AgentTurnResult:
        del assets
        await self.release.wait()
        return AgentTurnResult("Nothing to change.", "", (), request.document, 1, 10)


class LeaseStub:
    async def renew(self) -> bool:
        return True

    async def release(self) -> None:
        return None


async def test_a_client_that_leaves_mid_turn_gets_exactly_one_commit(env: StudioEnv) -> None:
    project = await env.service.create_project(env.user, ProjectCreateRequest(name="Turns"))
    runner = SlowRunner()
    agent = StudioAgentService(env.service, runner, FakeScreen())
    request = AgentTurnCreateRequest(message="thanks", base_version=project.version)
    lease = cast("StreamLease", LeaseStub())
    stream = stream_turn(lambda emit: agent.run_turn(env.user, project.id, request, emit), lease)

    first = await anext(stream)
    await stream.aclose()
    runner.release.set()
    await asyncio.gather(*RUNNING_TURNS)

    assert b"turn.started" in first
    async with env.resources.database.transaction() as session:
        rows = list(
            await session.scalars(
                select(CreditReservation.status).where(
                    CreditReservation.ref_type == AGENT_TURN_REFERENCE, CreditReservation.user_id == env.user
                )
            )
        )
    assert rows == ["committed"]
    await assert_ledger_clean(env)
