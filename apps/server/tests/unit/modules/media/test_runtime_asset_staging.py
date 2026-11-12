from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import cast

import pytest
from tests.fakes.runtime_assets import RuntimeAssetWorld
from tests.fakes.storage import InMemoryStorage

from motionile.core.errors import AppError
from motionile.core.storage.base import Storage
from motionile.engine.render.models import Aspect, PageError, RenderEngineConfig
from motionile.engine.render.runtime import RuntimeVersion
from motionile.engine.render.sandbox import PageSpec, RenderSandbox, RuntimeAssetPayload
from motionile.engine.render.synthetic import SyntheticScene, build_synthetic_narration
from motionile.engine.render.validate import ValidationPage
from motionile.modules.media import runtime_asset_sources
from motionile.modules.media.check_browser import EngineCheckBrowser, composition_runtime
from motionile.modules.media.domain import RenderFailureCode
from motionile.modules.media.pipeline.ports import BrowserValidation
from motionile.modules.media.pipeline.toolchain import EngineBrowser, engine_runtime_assets
from motionile.modules.media.ports import Transaction
from motionile.modules.media.runtime_asset_source import (
    LOAD_BATCH_SIZE,
    NoRuntimeAssets,
    RuntimeAssetData,
    RuntimeAssetKind,
    RuntimeAssetSource,
    RuntimeAssetSources,
    RuntimeAssetStagingError,
    quoted_slugs,
    stage_runtime_assets,
)
from motionile.modules.runtime_assets import (
    RuntimeAssetIntegrityError,
    RuntimeAssetPayloads,
    RuntimeAssetPayloadTooLargeError,
)

NARRATION = build_synthetic_narration([SyntheticScene("intro", "one two three four")])
V1_2_HEAD = '<script src="https://runtime.motionile.local/v1.2/motionile.js"></script>'
V1_1_HEAD = '<script src="https://runtime.motionile.local/v1.1/motionile.js"></script>'
SCENES = (
    '<script>Motionile.composition({scenes:[{id:"intro",libraries:["lottie","three"],'
    'components:[{"id":"phone","name":"deviceMockup","props":{"assetId":"device-phone"}}],'
    "build(ctx){ctx.lottie('icon-check');const three=ctx.three();three.texture(`texture-grid`);}}]});</script>"
)
LOTTIE = b'{"v":"5.7.0","fr":30}'
MAX_BYTES = 1_000_000


@dataclass(frozen=True, slots=True)
class Body:
    kind: RuntimeAssetKind
    content_type: str
    body: bytes


ENABLED: dict[str, Body] = {
    "icon-check": Body("lottie", "application/json", LOTTIE),
    "device-phone": Body("gltf", "model/gltf-binary", b"glTF-phone"),
    "texture-grid": Body("texture", "image/png", b"\x89PNG-grid"),
    "icon-unused": Body("lottie", "application/json", LOTTIE),
}


@dataclass
class FakeSource:
    enabled: Mapping[str, Body] = field(default_factory=lambda: dict(ENABLED))
    failure: Exception | None = None
    extra: Mapping[str, Body] = field(default_factory=dict[str, Body])
    calls: list[tuple[str, ...]] = field(default_factory=list[tuple[str, ...]])

    async def load(self, slugs: Collection[str]) -> Mapping[str, RuntimeAssetData]:
        self.calls.append(tuple(slugs))
        if self.failure is not None:
            raise self.failure
        return {**{slug: self.enabled[slug] for slug in slugs if slug in self.enabled}, **self.extra}


@dataclass
class StoppingOpener:
    specs: list[PageSpec] = field(default_factory=list[PageSpec])

    async def open_page(self, spec: PageSpec) -> ValidationPage:
        self.specs.append(spec)
        raise PageError(["stopped after opening"])


def composition(head: str = V1_2_HEAD, scenes: str = SCENES) -> str:
    body = f'<section data-scene="intro"></section>{scenes}'
    return f"<!doctype html><html><head>{head}</head><body>{body}</body></html>"


def test_quoted_slugs_cover_double_single_and_backtick_literals() -> None:
    html = 'a "icon-check" b \'device-phone\' c `texture-grid` d "Not-A-Slug" "two words" "-x" "x-"'

    assert quoted_slugs(html) == ("device-phone", "icon-check", "texture-grid")


def test_quoted_slugs_find_overlapping_literals_and_skip_long_ones() -> None:
    long_slug = "a" * 65

    assert quoted_slugs("'a''b' \"c\"'d'") == ("a", "b", "c", "d")
    assert quoted_slugs(f'"{long_slug}" "{"b" * 64}"') == ("b" * 64,)


async def test_a_v1_2_composition_stages_every_enabled_slug_it_names() -> None:
    source = FakeSource()

    staged = await stage_runtime_assets(source, composition(), RuntimeVersion.V1_2, max_total_bytes=MAX_BYTES)

    assert sorted(staged) == ["device-phone", "icon-check", "texture-grid"]
    assert staged["icon-check"] == ENABLED["icon-check"]
    assert len(source.calls) == 1


async def test_a_composition_without_an_enabled_slug_stages_nothing() -> None:
    source = FakeSource(enabled={"icon-unused": ENABLED["icon-unused"]})

    assert await stage_runtime_assets(source, composition(), RuntimeVersion.V1_2, max_total_bytes=MAX_BYTES) == {}
    assert await stage_runtime_assets(source, "<html></html>", RuntimeVersion.V1_2, max_total_bytes=MAX_BYTES) == {}


@pytest.mark.parametrize("runtime", [RuntimeVersion.V1, RuntimeVersion.V1_1])
async def test_runtime_1_and_1_1_compositions_never_call_the_source(runtime: RuntimeVersion) -> None:
    source = FakeSource()

    staged = await stage_runtime_assets(source, composition(V1_1_HEAD), runtime, max_total_bytes=MAX_BYTES)

    assert staged == {}
    assert source.calls == []


async def test_slugs_the_source_was_not_asked_for_are_dropped() -> None:
    source = FakeSource(extra={"smuggled": ENABLED["icon-unused"]})

    staged = await stage_runtime_assets(source, composition(), RuntimeVersion.V1_2, max_total_bytes=MAX_BYTES)

    assert "smuggled" not in staged


async def test_the_byte_budget_covers_every_batch() -> None:
    names = sorted(f"icon-{index}" for index in range(LOAD_BATCH_SIZE + 1))
    enabled = {name: Body("lottie", "application/json", b"x" * 10) for name in (names[0], names[-1])}
    source = FakeSource(enabled=enabled)
    html = composition(scenes=" ".join(f"'{name}'" for name in names))

    with pytest.raises(RuntimeAssetStagingError) as raised:
        await stage_runtime_assets(source, html, RuntimeVersion.V1_2, max_total_bytes=15)

    assert raised.value.code is RenderFailureCode.RUNTIME_ASSETS_TOO_LARGE
    assert len(source.calls) == 2
    assert await stage_runtime_assets(FakeSource(enabled=enabled), html, RuntimeVersion.V1_2, max_total_bytes=20)


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (RuntimeAssetPayloadTooLargeError(), RenderFailureCode.RUNTIME_ASSETS_TOO_LARGE),
        (RuntimeAssetIntegrityError(), RenderFailureCode.RUNTIME_ASSET_INTEGRITY),
    ],
)
async def test_source_refusals_become_staging_failures(failure: AppError, code: RenderFailureCode) -> None:
    with pytest.raises(RuntimeAssetStagingError) as raised:
        await stage_runtime_assets(
            FakeSource(failure=failure), composition(), RuntimeVersion.V1_2, max_total_bytes=MAX_BYTES
        )

    assert raised.value.code is code
    assert raised.value.message


async def test_other_source_errors_propagate() -> None:
    with pytest.raises(AppError, match="boom"):
        await stage_runtime_assets(
            FakeSource(failure=AppError("boom")), composition(), RuntimeVersion.V1_2, max_total_bytes=MAX_BYTES
        )


async def test_an_empty_registry_stages_nothing_and_refuses_a_second_factory() -> None:
    sources = RuntimeAssetSources()
    world = RuntimeAssetWorld()
    storage = InMemoryStorage()

    assert not sources.registered
    assert isinstance(sources.source(world.transaction, storage, max_total_bytes=1), NoRuntimeAssets)
    assert await NoRuntimeAssets().load(["icon-check"]) == {}

    def factory(transaction: Transaction, storage: Storage, *, max_total_bytes: int) -> RuntimeAssetSource:
        del transaction, storage, max_total_bytes
        return FakeSource()

    sources.register(factory)
    sources.register(factory)
    with pytest.raises(ValueError, match="already registered"):
        sources.register(RuntimeAssetPayloads)
    assert isinstance(sources.source(world.transaction, storage, max_total_bytes=1), FakeSource)


def test_the_runtime_assets_package_registers_its_payload_source() -> None:
    source = runtime_asset_sources.source(RuntimeAssetWorld().transaction, InMemoryStorage(), max_total_bytes=7)

    assert runtime_asset_sources.registered
    assert isinstance(source, RuntimeAssetPayloads)


def test_staged_assets_convert_to_engine_payloads() -> None:
    converted = engine_runtime_assets({"icon-check": ENABLED["icon-check"]})

    assert converted == {"icon-check": RuntimeAssetPayload("lottie", "application/json", LOTTIE)}
    assert converted["icon-check"].window_payload()["text"] == LOTTIE.decode()


async def test_a_v1_2_validation_puts_the_payloads_in_the_page_spec() -> None:
    staged = await stage_runtime_assets(FakeSource(), composition(), RuntimeVersion.V1_2, max_total_bytes=MAX_BYTES)
    opener = StoppingOpener()
    browser = EngineBrowser(cast("RenderSandbox", opener), RenderEngineConfig())

    with pytest.raises(PageError):
        await browser.validate(
            BrowserValidation(composition(), NARRATION, [Aspect.LANDSCAPE], 7, runtime_assets=staged)
        )

    spec = opener.specs[0]
    assert spec.runtime_assets["icon-check"] == RuntimeAssetPayload("lottie", "application/json", LOTTIE)
    assert sorted(spec.runtime_assets) == ["device-phone", "icon-check", "texture-grid"]


async def test_a_validation_without_staged_assets_has_an_empty_page_spec() -> None:
    opener = StoppingOpener()
    browser = EngineBrowser(cast("RenderSandbox", opener), RenderEngineConfig())

    with pytest.raises(PageError):
        await browser.validate(BrowserValidation(composition(V1_1_HEAD), NARRATION, [Aspect.LANDSCAPE], 7))

    assert opener.specs[0].runtime_assets == {}


def test_the_check_browser_reads_the_runtime_from_the_document() -> None:
    assert composition_runtime(composition()) is RuntimeVersion.V1_2
    assert composition_runtime(composition(V1_1_HEAD)) is RuntimeVersion.V1


@pytest.mark.parametrize(
    ("head", "expected"), [(V1_2_HEAD, ["device-phone", "icon-check", "texture-grid"]), (V1_1_HEAD, [])]
)
async def test_composition_checks_stage_runtime_assets_only_for_v1_2(head: str, expected: list[str]) -> None:
    source = FakeSource()
    opener = StoppingOpener()
    browser = EngineCheckBrowser(cast("RenderSandbox", opener), source, max_runtime_asset_bytes=MAX_BYTES)

    with pytest.raises(PageError):
        await browser.validate(composition(head), NARRATION, [Aspect.LANDSCAPE], 7)

    assert sorted(opener.specs[0].runtime_assets) == expected
    assert bool(source.calls) is bool(expected)


async def test_a_composition_check_reports_a_staging_failure_as_a_page_error() -> None:
    opener = StoppingOpener()
    source = FakeSource(failure=RuntimeAssetIntegrityError())
    browser = EngineCheckBrowser(cast("RenderSandbox", opener), source, max_runtime_asset_bytes=MAX_BYTES)

    with pytest.raises(PageError, match="runtime_asset_integrity"):
        await browser.validate(composition(), NARRATION, [Aspect.LANDSCAPE], 7)

    assert opener.specs == []
