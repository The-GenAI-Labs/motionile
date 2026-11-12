from collections.abc import AsyncGenerator, Collection, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from tests.fakes.render_jobs import FakeBrowser, FakeToolchain
from tests.unit.modules.media.render_support import Rig, build_rig, render_options

from motionile.core.storage.base import Storage
from motionile.engine.render.models import ValidationReport
from motionile.modules.media.domain import RenderStage
from motionile.modules.media.pipeline import RenderPipeline
from motionile.modules.media.pipeline.ports import BrowserValidation, CaptureJob, RenderBrowser
from motionile.modules.media.pipeline.stages import build_stages
from motionile.modules.media.pipeline.stages.capturing import CapturingStage
from motionile.modules.media.ports import Transaction
from motionile.modules.media.runtime_asset_source import RuntimeAssetData, RuntimeAssetKind, RuntimeAssetSource

SCENES_SCRIPT = (
    '<script>Motionile.composition({scenes:[{id:"intro",libraries:["lottie"],'
    "build(ctx){ctx.lottie('icon-check');}},{id:\"outro\",build(ctx){}}]});</script>"
)


def composition(version: str) -> str:
    return (
        "<!doctype html><html><head>"
        f'<script src="https://runtime.motionile.local/{version}/motionile.js"></script></head><body>'
        '<section data-scene="intro"></section><section data-scene="outro"></section>'
        f"{SCENES_SCRIPT}</body></html>"
    )


@dataclass(frozen=True, slots=True)
class Body:
    kind: RuntimeAssetKind
    content_type: str
    body: bytes


@dataclass
class RecordingSource:
    enabled: Mapping[str, Body]
    calls: list[tuple[str, ...]] = field(default_factory=list[tuple[str, ...]])
    budgets: list[int] = field(default_factory=list[int])

    async def load(self, slugs: Collection[str]) -> Mapping[str, RuntimeAssetData]:
        self.calls.append(tuple(slugs))
        return {slug: self.enabled[slug] for slug in slugs if slug in self.enabled}

    def factory(self, transaction: Transaction, storage: Storage, *, max_total_bytes: int) -> RuntimeAssetSource:
        del transaction, storage
        self.budgets.append(max_total_bytes)
        return self


@dataclass
class RecordingBrowser(FakeBrowser):
    seen: list[Mapping[str, RuntimeAssetData]] = field(default_factory=list[Mapping[str, RuntimeAssetData]])

    async def validate(self, job: BrowserValidation) -> ValidationReport:
        self.seen.append(job.runtime_assets)
        return await super().validate(job)

    async def capture(self, job: CaptureJob) -> None:
        self.seen.append(job.runtime_assets)
        await super().capture(job)


@dataclass
class RecordingToolchain(FakeToolchain):
    seen: list[Mapping[str, RuntimeAssetData]] = field(default_factory=list[Mapping[str, RuntimeAssetData]])

    @asynccontextmanager
    async def browser(self) -> AsyncGenerator[RenderBrowser]:
        yield RecordingBrowser(self, self.seen)


ICON = Body("lottie", "application/json", b'{"v":"5.7.0"}')


def pipeline_with(rig: Rig, source: RecordingSource) -> RenderPipeline:
    stages = build_stages(rig.deps)
    stages[RenderStage.CAPTURING] = CapturingStage(rig.deps, source.factory)
    return RenderPipeline(rig.deps, stages)


def recording_rig(tmp_path: Path) -> tuple[Rig, RecordingToolchain]:
    toolchain = RecordingToolchain()
    return build_rig(tmp_path / "work", toolchain=toolchain), toolchain


async def test_a_v1_2_render_hands_its_runtime_assets_to_validation_and_every_capture(tmp_path: Path) -> None:
    rig, toolchain = recording_rig(tmp_path)
    source = RecordingSource({"icon-check": ICON, "icon-unused": ICON})
    render_id = await rig.queue_render(render_options(runtimeVersion="1.2"), composition("v1.2"))

    await pipeline_with(rig, source).run(render_id)

    render = rig.render(render_id)
    assert render.status == "completed", render.error_message
    assert len(toolchain.seen) == 1 + len(render_options().aspects)
    assert all(dict(seen) == {"icon-check": ICON} for seen in toolchain.seen)
    assert len(source.calls) == 1
    assert source.budgets == [rig.deps.settings.render.max_runtime_asset_bytes]


async def test_a_v1_1_render_never_asks_for_runtime_assets(tmp_path: Path) -> None:
    rig, toolchain = recording_rig(tmp_path)
    source = RecordingSource({"icon-check": ICON})
    render_id = await rig.queue_render(render_options(runtimeVersion="1.1"), composition("v1.1"))

    await pipeline_with(rig, source).run(render_id)

    render = rig.render(render_id)
    assert render.status == "completed", render.error_message
    assert source.calls == []
    assert all(not seen for seen in toolchain.seen)


async def test_runtime_assets_over_the_budget_fail_the_render_with_their_code(tmp_path: Path) -> None:
    rig, toolchain = recording_rig(tmp_path)
    large = Body("lottie", "application/json", b"x" * (rig.deps.settings.render.max_runtime_asset_bytes + 1))
    source = RecordingSource({"icon-check": large})
    render_id = await rig.queue_render(render_options(runtimeVersion="1.2"), composition("v1.2"))

    await pipeline_with(rig, source).run(render_id)

    render = rig.render(render_id)
    assert render.status == "failed"
    assert render.error_code == "runtime_assets_too_large"
    assert toolchain.seen == []
