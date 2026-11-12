import argparse
import asyncio
import json
import math
import os
import re
import statistics
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final, cast

from motionile.engine.ai.scenes.composer import compose
from motionile.engine.ai.scenes.models import SceneModuleV2
from motionile.engine.ai.scenes.static_checks import check_scene_module
from motionile.engine.ai.scenes.style_tokens import DEFAULT_STYLE_TOKENS
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.ffmpeg import FfmpegTools
from motionile.engine.render.capture import CaptureRequest, ChunkPlan, FrameSink, capture_aspect
from motionile.engine.render.models import Aspect, RenderEngineConfig
from motionile.engine.render.runtime.libraries import load_library_registry
from motionile.engine.render.sandbox import PageSpec, RenderSandbox, RuntimeAssetKind, RuntimeAssetPayload
from motionile.engine.render.sanitize import sanitize_composition
from motionile.engine.render.synthetic import SyntheticScene, build_synthetic_narration

SERVER_ROOT: Final = Path(__file__).resolve().parents[1]
FIXTURES: Final = SERVER_ROOT / "tests" / "fixtures" / "llm" / "scene"
SEED_ROOT: Final = SERVER_ROOT / "seeds" / "runtime_assets"
SEED_RECORD: Final = "licence.json"
SEED_CONTENT_TYPES: Final[Mapping[str, str]] = {
    ".json": "application/json",
    ".glb": "model/gltf-binary",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
}
SEED_KINDS: Final[Mapping[str, RuntimeAssetKind]] = {
    "lottie": "lottie",
    "gltf": "gltf",
    "texture": "texture",
    "environment": "environment",
}
QUOTED_SLUG: Final = re.compile(r"""(?=(["'`])([a-z0-9]+(?:-[a-z0-9]+)*)\1)""")
SCENE_ID: Final = "bench"
SCENE_PLACEHOLDER: Final = "{{sceneId}}"
ASPECT: Final = Aspect.LANDSCAPE
SEED: Final = 20261112
BASELINE: Final = "gsap"
MIN_SECONDS: Final = 1.0
MAX_SECONDS: Final = 120.0
LIBRARIES: Final = ("gsap", "three", "lottie", "anime", "pixi", "canvas2d", "d3", "katex", "rough", "noise")
FIXTURE_FOR: Final[Mapping[str, str]] = {
    "lottie": "library-icon",
    "pixi": "library-particles",
    "canvas2d": "library-pattern",
    "d3": "library-chart",
    "katex": "library-equation",
    "rough": "library-sketch",
}
NARRATION_WORDS: Final = (
    "So",
    "the",
    "result",
    "passes",
    "every",
    "check,",
    "and",
    "therefore",
    "the",
    "latency",
    "across",
    "Asia,",
    "Europe",
    "and",
    "America",
    "stays",
    "low",
    "today",
)
CAPTURE_NOTE: Final = "capture only: page load, seeks and screenshots; encoding is out of scope"

GSAP_BUILDER: Final = """const title = document.createElement("h2");
title.className = "mo-title title";
ctx.root.append(title);
const latest = Math.max(ctx.duration - 0.3, 0);
ctx.words.forEach((word, index) => {
  const node = document.createElement("span");
  node.className = "word";
  node.textContent = word.text;
  title.append(node);
  ctx.timeline.from(node, { opacity: 0, y: 24, duration: 0.3, ease: "power3.out" }, Math.min(ctx.at(index), latest));
});
const bars = document.createElement("div");
bars.className = "bars";
ctx.root.append(bars);
const swings = Math.max(Math.floor(ctx.duration) - 1, 0);
[0.4, 0.8, 0.55, 1, 0.65].forEach((level, index) => {
  const bar = document.createElement("div");
  bar.className = "bar";
  bars.append(bar);
  ctx.timeline.fromTo(
    bar,
    { scaleY: 0.1 },
    { scaleY: level, duration: 1, ease: "sine.inOut", repeat: swings, yoyo: true },
    Math.min(index * 0.1, latest),
  );
});"""

GSAP_CSS: Final = """.mo-s-{{sceneId}} {
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  gap: calc(var(--mo-unit) * 4);
}
.mo-s-{{sceneId}} .title {
  text-align: center;
  color: var(--mo-text);
}
.mo-s-{{sceneId}} .word {
  display: inline-block;
  margin-inline: 0.14em;
}
.mo-s-{{sceneId}} .bars {
  display: flex;
  flex-direction: row;
  align-items: flex-end;
  gap: calc(var(--mo-unit) * 2);
  height: calc(var(--mo-unit) * 16);
}
.mo-s-{{sceneId}} .bar {
  width: calc(var(--mo-unit) * 6);
  height: 100%;
  background: var(--mo-accent);
  transform-origin: 50% 100%;
}"""

THREE_BUILDER: Final = """const heading = document.createElement("h2");
heading.className = "mo-title heading";
heading.textContent = "Every screen";
ctx.root.append(heading);
const view = ctx.three({ fov: 35, position: [0, 0, 8] }, (time) => spin(time));
const { THREE, scene } = view;
const phone = view.gltf("device-phone");
phone.scale.setScalar(2.4);
phone.position.y = -0.3;
const backdrop = new THREE.Mesh(
  new THREE.PlaneGeometry(16, 9),
  new THREE.MeshStandardMaterial({ map: view.texture("texture-grid"), roughness: 0.9 }),
);
backdrop.position.z = -3;
scene.add(backdrop, phone, new THREE.AmbientLight(0xffffff, 0.6));
const sun = new THREE.DirectionalLight(0xffffff, 1.3);
sun.position.set(3, 4, 5);
scene.add(sun);
function spin(time) {
  const seconds = time / 1000;
  phone.rotation.y = -0.9 + Math.min(seconds, ctx.duration) * 0.3;
  phone.rotation.x = 0.12 * Math.sin(seconds * 0.7);
}
ctx.timeline.from(heading, { opacity: 0, y: 24, duration: 0.5, ease: "power3.out" }, 0.1);"""

THREE_CSS: Final = """.mo-s-{{sceneId}} {
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  align-items: center;
}
.mo-s-{{sceneId}} .heading {
  text-align: center;
}"""

ANIME_BUILDER: Final = """const row = document.createElement("div");
row.className = "row";
ctx.root.append(row);
const boxes = Array.from({ length: 12 }, () => {
  const box = document.createElement("div");
  box.className = "box";
  row.append(box);
  return box;
});
const total = Math.max(ctx.duration * 1000, 1000);
const half = total * 0.25;
const stagger = total * 0.04;
ctx.anime((anime) => {
  const timeline = anime.createTimeline({ autoplay: false });
  boxes.forEach((box, index) => {
    timeline.add(box, { translateY: -120, rotate: 180, duration: half }, index * stagger);
    timeline.add(box, { translateY: 0, rotate: 360, duration: half }, index * stagger + half);
  });
  return timeline;
});"""

ANIME_CSS: Final = """.mo-s-{{sceneId}} {
  display: flex;
  justify-content: center;
  align-items: center;
}
.mo-s-{{sceneId}} .row {
  display: flex;
  flex-direction: row;
  gap: calc(var(--mo-unit) * 2);
}
.mo-s-{{sceneId}} .box {
  width: calc(var(--mo-unit) * 6);
  height: calc(var(--mo-unit) * 6);
  background: var(--mo-accent);
  border-radius: calc(var(--mo-unit) * 1);
}"""

NOISE_BUILDER: Final = """const title = document.createElement("h2");
title.className = "mo-title mo-card title";
title.textContent = "How wind moves";
const layer = document.createElement("div");
layer.className = "field";
ctx.root.append(layer, title);
const field = ctx.noise("drift");
const rand = ctx.random("dots");
const { width, height } = ctx.stage;
const steps = Math.max(Math.round(ctx.duration * 4), 1);
const span = ctx.duration / steps;
for (let index = 0; index < 80; index += 1) {
  const dot = document.createElement("div");
  dot.className = "dot";
  layer.append(dot);
  const baseX = rand() * width;
  const baseY = rand() * height;
  gsap.set(dot, { x: baseX, y: baseY });
  const keyframes = [];
  for (let step = 1; step <= steps; step += 1) {
    const time = step * span;
    keyframes.push({
      x: baseX + field.noise3D(index * 0.37, 0, time * 0.3) * width * 0.08,
      y: baseY + field.noise3D(0, index * 0.37, time * 0.3) * height * 0.08,
      duration: span,
    });
  }
  ctx.timeline.to(dot, { keyframes, ease: "none" }, 0);
}
ctx.timeline.from(title, { opacity: 0, y: 24, duration: 0.6, ease: "power3.out" }, 0.2);"""

NOISE_CSS: Final = """.mo-s-{{sceneId}} {
  display: flex;
  justify-content: center;
  align-items: center;
}
.mo-s-{{sceneId}} .field {
  position: absolute;
  inset: 0;
}
.mo-s-{{sceneId}} .dot {
  position: absolute;
  left: 0;
  top: 0;
  width: calc(var(--mo-unit) * 1.5);
  height: calc(var(--mo-unit) * 1.5);
  border-radius: 999px;
  background: var(--mo-accent);
  opacity: 0.7;
}
.mo-s-{{sceneId}} .title {
  position: relative;
  text-align: center;
  color: var(--mo-text);
}"""


@dataclass(frozen=True, slots=True)
class BuiltScene:
    builder: str
    css: str
    libraries: tuple[str, ...]


BUILT_SCENES: Final[Mapping[str, BuiltScene]] = {
    "gsap": BuiltScene(GSAP_BUILDER, GSAP_CSS, ()),
    "three": BuiltScene(THREE_BUILDER, THREE_CSS, ("three",)),
    "anime": BuiltScene(ANIME_BUILDER, ANIME_CSS, ("anime",)),
    "noise": BuiltScene(NOISE_BUILDER, NOISE_CSS, ("noise",)),
}


@dataclass(frozen=True, slots=True)
class BenchmarkScene:
    library: str
    source: str
    module: SceneModuleV2


@dataclass(frozen=True, slots=True)
class SceneRef:
    id: str


@dataclass(frozen=True, slots=True)
class BenchmarkStoryboard:
    scenes: tuple[SceneRef, ...]
    title: str = "Library benchmark"
    language: str = "en"
    aspects: tuple[str, ...] = (ASPECT.value,)


@dataclass(frozen=True, slots=True)
class LibraryMeasurement:
    library: str
    source: str
    libraries: tuple[str, ...]
    frames: int
    video_seconds: float
    capture_seconds: float
    seconds_per_video_second: float
    ms_per_frame: float
    measured_weight: int
    manifest_weight: int


@dataclass(frozen=True, slots=True)
class CaptureTiming:
    frames: int
    seconds: float


@dataclass
class DiscardingSink:
    frames: int = 0

    async def write(self, frame: bytes) -> None:
        del frame
        self.frames += 1

    async def finish(self) -> Path | None:
        return None

    async def abort(self) -> None:
        return None


async def discarding_sink(aspect: Aspect, chunk: ChunkPlan) -> FrameSink:
    del aspect, chunk
    return DiscardingSink()


def fixture_module(name: str, scene_id: str, root: Path = FIXTURES) -> SceneModuleV2:
    text = (root / f"{name}.json").read_text(encoding="utf-8").replace(SCENE_PLACEHOLDER, scene_id)
    return SceneModuleV2.model_validate_json(text)


def built_module(library: str, scene_id: str) -> SceneModuleV2:
    scene = BUILT_SCENES[library]
    return SceneModuleV2.model_validate(
        {
            "version": 2,
            "sceneId": scene_id,
            "builder": scene.builder,
            "css": scene.css.replace(SCENE_PLACEHOLDER, scene_id),
            "libraries": list(scene.libraries),
        }
    )


def benchmark_scene(library: str, scene_id: str = SCENE_ID, root: Path = FIXTURES) -> BenchmarkScene:
    fixture = FIXTURE_FOR.get(library)
    if fixture is not None:
        return BenchmarkScene(library, fixture, fixture_module(fixture, scene_id, root))
    if library in BUILT_SCENES:
        return BenchmarkScene(library, "built-in", built_module(library, scene_id))
    raise ValueError(f"{library} has no benchmark scene")


def seed_payloads(root: Path = SEED_ROOT) -> dict[str, RuntimeAssetPayload]:
    payloads: dict[str, RuntimeAssetPayload] = {}
    for directory in sorted(path for path in root.iterdir() if (path / SEED_RECORD).is_file()):
        record = cast("dict[str, object]", json.loads((directory / SEED_RECORD).read_text(encoding="utf-8")))
        path = directory / str(record["file"])
        kind = SEED_KINDS.get(str(record["kind"]))
        if kind is None:
            raise ValueError(f"the runtime asset seed {directory.name} has an unknown kind")
        payloads[str(record["slug"])] = RuntimeAssetPayload(kind, SEED_CONTENT_TYPES[path.suffix], path.read_bytes())
    return payloads


def staged_payloads(html: str, available: Mapping[str, RuntimeAssetPayload]) -> dict[str, RuntimeAssetPayload]:
    named = {match[2] for match in QUOTED_SLUG.finditer(html)}
    return {slug: payload for slug, payload in available.items() if slug in named}


def scene_libraries(module: SceneModuleV2) -> tuple[str, ...]:
    return (BASELINE, *(name for name in module.libraries if name != BASELINE))


def static_problems(module: SceneModuleV2, runtime_assets: Sequence[str]) -> list[str]:
    return [finding.code.value for finding in check_scene_module(module, runtime_assets=runtime_assets)]


def spoken(words: Sequence[str], scene_id: str) -> NarrationDocument:
    return build_synthetic_narration([SyntheticScene(scene_id, " ".join(words))])


def benchmark_narration(seconds: float, scene_id: str = SCENE_ID) -> NarrationDocument:
    target_ms = round(seconds * 1000)
    words = [NARRATION_WORDS[0]]
    while True:
        candidate = [*words, NARRATION_WORDS[len(words) % len(NARRATION_WORDS)]]
        if spoken(candidate, scene_id).total_duration_ms > target_ms:
            break
        words = candidate
    narration = spoken(words, scene_id)
    scene = narration.scenes[0].model_copy(update={"duration_ms": max(target_ms, narration.total_duration_ms)})
    return narration.model_copy(update={"total_duration_ms": scene.duration_ms, "scenes": (scene,)})


def compose_scene(scene: BenchmarkScene) -> str:
    storyboard = BenchmarkStoryboard(scenes=(SceneRef(scene.module.scene_id),))
    html = compose([scene.module], storyboard, DEFAULT_STYLE_TOKENS)
    sanitized = sanitize_composition(html, scene_ids=[scene.module.scene_id])
    sanitized.raise_for_errors()
    return sanitized.html


def round_half_up(value: float) -> int:
    return math.floor(value + 0.5)


def measured_weight(seconds_per_video_second: float, baseline_seconds_per_video_second: float) -> int:
    if baseline_seconds_per_video_second <= 0:
        raise ValueError("the baseline must take a positive time")
    return max(1, round_half_up(seconds_per_video_second / baseline_seconds_per_video_second))


def ordered_libraries(requested: Sequence[str]) -> list[str]:
    unique = list(dict.fromkeys(requested))
    return [BASELINE, *(name for name in unique if name != BASELINE)]


def build_measurements(
    scenes: Sequence[BenchmarkScene],
    timings: Mapping[str, CaptureTiming],
    *,
    fps: int,
    manifest_weights: Mapping[str, int],
) -> list[LibraryMeasurement]:
    baseline = timings[BASELINE]
    baseline_rate = baseline.seconds / (baseline.frames / fps)
    measurements: list[LibraryMeasurement] = []
    for scene in scenes:
        timing = timings[scene.library]
        video_seconds = timing.frames / fps
        rate = timing.seconds / video_seconds
        measurements.append(
            LibraryMeasurement(
                library=scene.library,
                source=scene.source,
                libraries=scene_libraries(scene.module),
                frames=timing.frames,
                video_seconds=round(video_seconds, 2),
                capture_seconds=round(timing.seconds, 2),
                seconds_per_video_second=round(rate, 3),
                ms_per_frame=round(timing.seconds * 1000 / timing.frames, 1),
                measured_weight=measured_weight(rate, baseline_rate),
                manifest_weight=manifest_weights[scene.library],
            )
        )
    return measurements


def format_table(measurements: Sequence[LibraryMeasurement]) -> str:
    header = (
        "Library",
        "Scene libraries",
        "Scene",
        "Frames",
        "Capture s",
        "s per video s",
        "ms per frame",
        "Measured weight",
        "Manifest weight",
    )
    rows = [
        (
            item.library,
            ", ".join(item.libraries),
            item.source,
            str(item.frames),
            f"{item.capture_seconds:.2f}",
            f"{item.seconds_per_video_second:.3f}",
            f"{item.ms_per_frame:.1f}",
            str(item.measured_weight),
            str(item.manifest_weight),
        )
        for item in measurements
    ]
    widths = [max(len(row[column]) for row in (header, *rows)) for column in range(len(header))]

    def line(values: Sequence[str]) -> str:
        return "| " + " | ".join(value.ljust(widths[column]) for column, value in enumerate(values)) + " |"

    divider = "| " + " | ".join("-" * width for width in widths) + " |"
    return "\n".join([line(header), divider, *(line(row) for row in rows)])


def format_summary(arguments: argparse.Namespace, cpus: int) -> str:
    return (
        f"{ASPECT.value} 1080p, {arguments.seconds:g} s scene, {arguments.fps} fps, {arguments.pages} capture page(s), "
        f"median of {arguments.runs} run(s), {cpus} CPUs; {CAPTURE_NOTE}. "
        f"Measured weight = (s per video s) / ({BASELINE} s per video s), rounded half up, at least 1."
    )


def report_json(arguments: argparse.Namespace, cpus: int, measurements: Sequence[LibraryMeasurement]) -> str:
    return json.dumps(
        {
            "aspect": ASPECT.value,
            "seconds": arguments.seconds,
            "fps": arguments.fps,
            "pages": arguments.pages,
            "runs": arguments.runs,
            "cpus": cpus,
            "baseline": BASELINE,
            "measures": CAPTURE_NOTE,
            "results": [asdict(item) for item in measurements],
        },
        indent=2,
    )


def scene_seconds(value: str) -> float:
    seconds = float(value)
    if not MIN_SECONDS <= seconds <= MAX_SECONDS:
        raise argparse.ArgumentTypeError(f"seconds must be between {MIN_SECONDS:g} and {MAX_SECONDS:g}")
    return seconds


def parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture one scene per runtime library at 1080p and report its render-cost weight against GSAP."
    )
    parser.add_argument("--libraries", nargs="+", default=list(LIBRARIES), choices=list(LIBRARIES))
    parser.add_argument("--seconds", type=scene_seconds, default=10.0, help="Scene length in seconds.")
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--pages", type=int, default=1, help="Parallel capture pages; 1 keeps numbers comparable.")
    parser.add_argument("--runs", type=int, default=1, help="Captures per library; the median is reported.")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of the Markdown table.")
    arguments = parser.parse_args(list(argv))
    if arguments.runs < 1:
        parser.error("--runs must be at least 1")
    return arguments


async def time_capture(
    sandbox: RenderSandbox, request: CaptureRequest, config: RenderEngineConfig, runs: int
) -> CaptureTiming:
    await sandbox.browser_for(
        PageSpec(html=request.html, narration=request.narration, aspect=request.aspect, seed=request.seed)
    )
    durations: list[float] = []
    frames = 0
    for _ in range(runs):
        started = time.perf_counter()
        result = await capture_aspect(sandbox, request, config, discarding_sink)
        durations.append(time.perf_counter() - started)
        frames = result.total_frames
    return CaptureTiming(frames=frames, seconds=statistics.median(durations))


async def run(arguments: argparse.Namespace) -> int:
    names = ordered_libraries(arguments.libraries)
    scenes = [benchmark_scene(name) for name in names]
    available = seed_payloads()
    for scene in scenes:
        problems = static_problems(scene.module, list(available))
        if problems:
            raise SystemExit(f"The {scene.library} benchmark scene fails the static checks: {', '.join(problems)}")
    narration = benchmark_narration(arguments.seconds)
    registry = load_library_registry()
    manifest_weights = {name: registry.get(name).render_cost_weight for name in names}
    cpus = os.cpu_count() or 1
    timings: dict[str, CaptureTiming] = {}
    with tempfile.TemporaryDirectory(prefix="motionile-bench-libraries-") as directory:
        config = RenderEngineConfig(
            fps=arguments.fps,
            parallel_pages=arguments.pages,
            webgl_parallel_pages=arguments.pages,
            tail_ms=0,
            work_directory=Path(directory),
            tools=FfmpegTools(ffmpeg=arguments.ffmpeg, ffprobe=arguments.ffprobe),
        )
        async with RenderSandbox(config) as sandbox:
            for scene in scenes:
                html = compose_scene(scene)
                request = CaptureRequest(html, narration, ASPECT, SEED, runtime_assets=staged_payloads(html, available))
                timings[scene.library] = await time_capture(sandbox, request, config, arguments.runs)
                sys.stderr.write(f"{scene.library}: {timings[scene.library].seconds:.2f} s\n")
    measurements = build_measurements(scenes, timings, fps=arguments.fps, manifest_weights=manifest_weights)
    if arguments.json:
        sys.stdout.write(report_json(arguments, cpus, measurements) + "\n")
    else:
        sys.stdout.write(format_summary(arguments, cpus) + "\n\n" + format_table(measurements) + "\n")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    arguments = parse_arguments(sys.argv[1:] if argv is None else argv)
    return asyncio.run(run(arguments))


if __name__ == "__main__":
    sys.exit(main())
