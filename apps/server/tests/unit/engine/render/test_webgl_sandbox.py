from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest
from playwright.async_api import Browser, BrowserContext, Route
from tests.fakes.render import FakePageOpener, RecordingSinks
from tests.library_support import fixture_rules

from motionile.engine.render.capture import CaptureRequest, available_memory_mb, capture_aspect, page_limit
from motionile.engine.render.models import (
    Aspect,
    NondeterministicLoopError,
    RenderEngineConfig,
    RenderLimits,
    SandboxTimeoutError,
    SceneTooHeavyError,
    ShaderTimeoutError,
    WebglUnavailableError,
    issue_from_error,
)
from motionile.engine.render.sandbox import (
    WEBGL_LAUNCH_ARGS,
    PageSpec,
    RenderSandbox,
    SandboxPage,
    chromium_launch_args,
    sandbox_launch_args,
    webgl_launch_args,
)
from motionile.engine.render.synthetic import SyntheticScene, build_synthetic_narration

NARRATION = build_synthetic_narration([SyntheticScene("main", "one two three four five six")])
THREE_URL = "https://runtime.motionile.local/v1.2/libraries/three@0.186.1/three.min.js"
D3_URL = "https://runtime.motionile.local/v1.2/libraries/d3@1.0.0/d3.min.js"
WEBGL_HTML = f'<html><script src="{THREE_URL}"></script></html>'
PLAIN_HTML = f'<html><script src="{D3_URL}"></script></html>'


def spec(html: str) -> PageSpec:
    return PageSpec(html=html, narration=NARRATION, aspect=Aspect.LANDSCAPE, seed=1)


@dataclass
class FakeProbePage:
    result: dict[str, Any]
    visited: list[str] = field(default_factory=list[str])

    async def goto(self, url: str) -> None:
        self.visited.append(url)

    async def evaluate(self, _script: str) -> dict[str, Any]:
        return self.result


@dataclass
class FakeProbeContext:
    page: FakeProbePage
    closed: bool = False

    async def new_page(self) -> FakeProbePage:
        return self.page

    async def close(self) -> None:
        self.closed = True


@dataclass
class FakeBrowser:
    arguments: list[str]
    webgl2: bool = True
    contexts: list[FakeProbeContext] = field(default_factory=list[FakeProbeContext])
    closed: bool = False

    async def new_context(self, **_options: Any) -> FakeProbeContext:
        context = FakeProbeContext(FakeProbePage({"available": self.webgl2, "renderer": "SwiftShader"}))
        self.contexts.append(context)
        return context

    async def close(self) -> None:
        self.closed = True


@dataclass
class FakeChromium:
    webgl2: bool = True
    launched: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    browsers: list[FakeBrowser] = field(default_factory=list[FakeBrowser])

    async def launch(self, **options: Any) -> FakeBrowser:
        self.launched.append(options)
        browser = FakeBrowser(list(options["args"]), webgl2=self.webgl2)
        self.browsers.append(browser)
        return browser


@dataclass
class FakePlaywright:
    chromium: FakeChromium

    async def stop(self) -> None:
        return None


@dataclass
class FakeStarter:
    chromium: FakeChromium

    async def start(self) -> FakePlaywright:
        return FakePlaywright(self.chromium)


def install(monkeypatch: pytest.MonkeyPatch, chromium: FakeChromium) -> None:
    monkeypatch.setattr("motionile.engine.render.sandbox.async_playwright", lambda: FakeStarter(chromium))


def test_compositions_without_webgl_launch_with_exactly_todays_arguments() -> None:
    config = RenderEngineConfig(parallel_pages=1)

    assert sandbox_launch_args(config, "m", webgl=False) == chromium_launch_args(config, "m")


def test_webgl_arguments_are_appended_and_never_disable_the_sandbox() -> None:
    config = RenderEngineConfig(parallel_pages=1)

    arguments = sandbox_launch_args(config, "m", webgl=True)

    assert arguments == [*chromium_launch_args(config, "m"), *WEBGL_LAUNCH_ARGS]
    assert webgl_launch_args() == ["--use-angle=swiftshader", "--use-gl=angle", "--enable-unsafe-swiftshader"]
    forbidden = ("--no-sandbox", "--disable-gpu-sandbox", "--in-process-gpu", "--ignore-gpu-blocklist")
    assert not any(argument.startswith(forbidden) for argument in arguments)


async def test_the_standard_browser_starts_without_webgl_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    chromium = FakeChromium()
    install(monkeypatch, chromium)

    sandbox = await RenderSandbox(RenderEngineConfig(parallel_pages=1), libraries=fixture_rules()).start()

    assert len(chromium.launched) == 1
    assert chromium.launched[0]["chromium_sandbox"] is True
    assert not set(WEBGL_LAUNCH_ARGS) & set(chromium.launched[0]["args"])
    await sandbox.close()


async def test_a_forced_webgl_sandbox_starts_with_webgl_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    chromium = FakeChromium()
    install(monkeypatch, chromium)

    sandbox = await RenderSandbox(RenderEngineConfig(parallel_pages=1, webgl=True), libraries=fixture_rules()).start()

    assert set(WEBGL_LAUNCH_ARGS) <= set(chromium.launched[0]["args"])
    await sandbox.close()


async def test_webgl_pages_get_a_second_browser_once_and_probe_it_once(monkeypatch: pytest.MonkeyPatch) -> None:
    chromium = FakeChromium()
    install(monkeypatch, chromium)
    sandbox = await RenderSandbox(RenderEngineConfig(parallel_pages=1), libraries=fixture_rules()).start()

    plain, plain_webgl = await sandbox.browser_for(spec(PLAIN_HTML))
    first, first_webgl = await sandbox.browser_for(spec(WEBGL_HTML))
    second, _ = await sandbox.browser_for(spec(WEBGL_HTML))

    assert plain_webgl is False
    assert first_webgl is True
    assert plain is cast("Browser", chromium.browsers[0])
    assert first is second is cast("Browser", chromium.browsers[1])
    assert set(WEBGL_LAUNCH_ARGS) <= set(chromium.launched[1]["args"])
    assert chromium.launched[1]["chromium_sandbox"] is True
    assert len(chromium.browsers[1].contexts) == 1
    assert chromium.browsers[1].contexts[0].closed is True
    assert chromium.browsers[1].contexts[0].page.visited == ["about:blank"]
    assert sandbox.webgl_available is True
    await sandbox.close()
    assert all(browser.closed for browser in chromium.browsers)


async def test_a_host_without_webgl2_fails_webgl_pages_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    chromium = FakeChromium(webgl2=False)
    install(monkeypatch, chromium)
    sandbox = await RenderSandbox(RenderEngineConfig(parallel_pages=1), libraries=fixture_rules()).start()

    with pytest.raises(WebglUnavailableError):
        await sandbox.open_page(spec(WEBGL_HTML))

    assert sandbox.webgl_available is False
    await sandbox.close()


def test_documents_without_libraries_never_need_webgl() -> None:
    sandbox = RenderSandbox(RenderEngineConfig(parallel_pages=1), libraries=fixture_rules())

    assert sandbox.needs_webgl(spec("<html></html>")) is False
    assert sandbox.needs_webgl(spec(PLAIN_HTML)) is False
    assert sandbox.needs_webgl(spec(WEBGL_HTML)) is True


def test_timeouts_on_webgl_pages_are_shader_timeouts() -> None:
    sandbox = RenderSandbox(RenderEngineConfig(parallel_pages=1), libraries=fixture_rules())
    webgl = SandboxPage(sandbox, cast("BrowserContext", object()), spec(WEBGL_HTML), webgl=True)
    plain = SandboxPage(sandbox, cast("BrowserContext", object()), spec(PLAIN_HTML))

    shader = webgl.timeout_error("slow")
    ordinary = plain.timeout_error("slow")

    assert isinstance(shader, ShaderTimeoutError)
    assert shader.code == "shader_timeout"
    assert type(ordinary) is SandboxTimeoutError


def test_library_errors_become_issues_with_details() -> None:
    heavy = issue_from_error(SceneTooHeavyError("globe", "triangles", 2_000_000, 1_500_000), aspect="16:9")
    loop = issue_from_error(NondeterministicLoopError(["requestAnimationFrame after start"]))

    assert (heavy.code, heavy.scene, heavy.aspect) == ("scene_too_heavy", "globe", "16:9")
    assert heavy.detail == {"metric": "triangles", "value": 2_000_000, "limit": 1_500_000}
    assert loop.code == "nondeterministic_loop"
    assert loop.detail == {"loops": ["requestAnimationFrame after start"]}
    assert issue_from_error(WebglUnavailableError("no")).kind == "runtime"


def test_render_limits_have_the_documented_defaults_and_payload() -> None:
    limits = RenderEngineConfig(parallel_pages=1).limits

    assert limits.window_payload() == {
        "maxDrawCalls": 400,
        "maxTriangles": 1_500_000,
        "maxTextureBytes": 268_435_456,
        "maxPixiObjects": 20_000,
    }
    with pytest.raises(ValueError, match="positive"):
        RenderLimits(max_triangles=0)
    with pytest.raises(ValueError, match="webgl_parallel_pages"):
        RenderEngineConfig(parallel_pages=1, webgl_parallel_pages=0)
    with pytest.raises(ValueError, match="webgl_page_memory_mb"):
        RenderEngineConfig(parallel_pages=1, webgl_page_memory_mb=10)


def test_webgl_pages_are_capped_by_the_setting_and_by_free_memory() -> None:
    config = RenderEngineConfig(parallel_pages=6, webgl_parallel_pages=3, webgl_page_memory_mb=512)

    assert page_limit(config, webgl=False, free_memory_mb=100) == 6
    assert page_limit(config, webgl=True, free_memory_mb=None) == 3
    assert page_limit(config, webgl=True, free_memory_mb=1_100) == 2
    assert page_limit(config, webgl=True, free_memory_mb=100) == 1
    assert (
        page_limit(RenderEngineConfig(parallel_pages=1, webgl_parallel_pages=4), webgl=True, free_memory_mb=None) == 1
    )


def test_free_memory_is_read_from_meminfo(tmp_path: Path) -> None:
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal: 8000000 kB\nMemAvailable:    2097152 kB\n", encoding="ascii")

    assert available_memory_mb(meminfo) == 2048
    assert available_memory_mb(tmp_path / "missing") is None
    meminfo.write_text("MemTotal: 1 kB\n", encoding="ascii")
    assert available_memory_mb(meminfo) is None


async def test_webgl_captures_start_fewer_workers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[bool] = []

    async def worker(*_arguments: object) -> list[int]:
        started.append(True)
        return []

    monkeypatch.setattr("motionile.engine.render.capture.available_memory_mb", lambda: None)
    monkeypatch.setattr("motionile.engine.render.capture.capture_worker", worker)
    narration = build_synthetic_narration([SyntheticScene("a", " ".join(["word"] * 40))])
    config = RenderEngineConfig(
        fps=10, chunk_seconds=1, parallel_pages=4, webgl_parallel_pages=2, work_directory=tmp_path, min_free_disk_mb=1
    )

    webgl = CaptureRequest("<html></html>", narration, Aspect.LANDSCAPE, 1, webgl=True)
    await capture_aspect(FakePageOpener(), webgl, config, RecordingSinks())
    webgl_workers = len(started)
    started.clear()
    plain = CaptureRequest("<html></html>", narration, Aspect.LANDSCAPE, 1, webgl=False)
    await capture_aspect(FakePageOpener(), plain, config, RecordingSinks())

    assert webgl_workers == 2
    assert len(started) == 4


def test_capture_requests_detect_webgl_from_the_document() -> None:
    assert CaptureRequest("<html></html>", NARRATION, Aspect.LANDSCAPE, 1).needs_webgl is False
    assert CaptureRequest(WEBGL_HTML, NARRATION, Aspect.LANDSCAPE, 1).needs_webgl is True
    assert CaptureRequest(WEBGL_HTML, NARRATION, Aspect.LANDSCAPE, 1, webgl=False).needs_webgl is False


@dataclass
class FakeRequest:
    url: str
    method: str = "GET"
    resource_type: str = "script"


@dataclass
class FakeRoute:
    request: FakeRequest
    fulfilled: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    async def fulfill(self, **options: Any) -> None:
        self.fulfilled.append(options)

    async def abort(self, reason: str) -> None:
        raise AssertionError(reason)


async def test_unknown_library_files_are_404_and_recorded_as_library_unknown() -> None:
    sandbox = RenderSandbox(RenderEngineConfig(parallel_pages=1), libraries=fixture_rules())
    page = SandboxPage(sandbox, cast("BrowserContext", object()), spec(PLAIN_HTML))
    unknown = FakeRoute(FakeRequest("https://runtime.motionile.local/v1.2/libraries/three@0.186.1/vendor/three.min.js"))
    other = FakeRoute(FakeRequest("https://runtime.motionile.local/v1.2/missing.js"))

    await page.handle_route(cast("Route", unknown))
    await page.handle_route(cast("Route", other))

    assert unknown.fulfilled[0]["status"] == 404
    assert other.fulfilled[0]["status"] == 404
    assert len(page.violations) == 1
    assert page.violations[0].startswith("library_unknown GET")
