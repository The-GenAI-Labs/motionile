import json

import pytest
from scripts.benchmark_libraries import (
    BASELINE,
    CAPTURE_NOTE,
    FIXTURE_FOR,
    LIBRARIES,
    SCENE_ID,
    BenchmarkScene,
    CaptureTiming,
    DiscardingSink,
    benchmark_narration,
    benchmark_scene,
    build_measurements,
    compose_scene,
    format_summary,
    format_table,
    measured_weight,
    ordered_libraries,
    parse_arguments,
    report_json,
    scene_libraries,
    seed_payloads,
    staged_payloads,
    static_problems,
)

from motionile.engine.render.runtime.libraries import LIBRARY_NAMES
from motionile.engine.render.sandbox import RuntimeAssetPayload


def scene(library: str) -> BenchmarkScene:
    return benchmark_scene(library)


def test_every_registry_library_has_a_benchmark_scene() -> None:
    assert frozenset(LIBRARIES) == LIBRARY_NAMES
    assert LIBRARIES[0] == BASELINE


@pytest.mark.parametrize("library", LIBRARIES)
def test_each_scene_declares_its_library_and_passes_the_static_checks(library: str) -> None:
    built = scene(library)

    assert built.module.version == 2
    assert built.module.scene_id == SCENE_ID
    assert library in scene_libraries(built.module)
    assert static_problems(built.module, list(seed_payloads())) == []


def test_fixture_scenes_come_from_the_library_fixtures_and_the_others_are_built_in() -> None:
    sources = {library: scene(library).source for library in LIBRARIES}

    assert {library: sources[library] for library in FIXTURE_FOR} == dict(FIXTURE_FOR)
    assert {library for library, source in sources.items() if source == "built-in"} == {
        "gsap",
        "three",
        "anime",
        "noise",
    }


def test_the_baseline_scene_uses_only_gsap() -> None:
    assert scene("gsap").module.libraries == []
    assert scene_libraries(scene("gsap").module) == ("gsap",)


@pytest.mark.parametrize(
    ("library", "slugs"),
    [("three", {"device-phone", "texture-grid"}), ("lottie", {"icon-check"}), ("gsap", set[str]()), ("d3", set[str]())],
)
def test_composed_scenes_stage_exactly_the_curated_assets_they_name(library: str, slugs: set[str]) -> None:
    html = compose_scene(scene(library))

    assert "runtime.motionile.local/v1.2/motionile.js" in html
    assert set(staged_payloads(html, seed_payloads())) == slugs


def test_staged_payloads_keep_only_quoted_slugs() -> None:
    available = {
        "icon-check": RuntimeAssetPayload("lottie", "application/json", b"{}"),
        "device-phone": RuntimeAssetPayload("gltf", "model/gltf-binary", b"glb"),
    }

    staged = staged_payloads("ctx.lottie('icon-check'); const device = phone;", available)

    assert staged == {"icon-check": available["icon-check"]}


@pytest.mark.parametrize("seconds", [10.0, 2.0, 1.0])
def test_the_narration_lasts_exactly_the_requested_seconds(seconds: float) -> None:
    narration = benchmark_narration(seconds)
    only = narration.scenes[0]

    assert len(narration.scenes) == 1
    assert only.id == SCENE_ID
    assert narration.total_duration_ms == only.duration_ms == round(seconds * 1000)
    assert only.words
    assert only.words[-1].end_ms <= only.duration_ms


def test_a_ten_second_narration_speaks_enough_words_for_the_fixture_cues() -> None:
    assert len(benchmark_narration(10).scenes[0].words) > 18


@pytest.mark.parametrize(
    ("rate", "baseline", "weight"),
    [(3.5, 3.5, 1), (5.25, 3.5, 2), (8.75, 3.5, 3), (8.74, 3.5, 2), (1.0, 3.5, 1), (21.0, 3.5, 6)],
)
def test_the_measured_weight_rounds_half_up_and_is_at_least_one(rate: float, baseline: float, weight: int) -> None:
    assert measured_weight(rate, baseline) == weight


def test_the_measured_weight_needs_a_positive_baseline() -> None:
    with pytest.raises(ValueError, match="positive"):
        measured_weight(1.0, 0.0)


def test_the_baseline_always_comes_first_once() -> None:
    assert ordered_libraries(["three", "gsap", "three", "d3"]) == ["gsap", "three", "d3"]
    assert ordered_libraries(["katex"]) == ["gsap", "katex"]


def test_measurements_are_normalised_per_video_second_against_gsap() -> None:
    scenes = [scene("gsap"), scene("three")]
    timings = {"gsap": CaptureTiming(frames=300, seconds=30.0), "three": CaptureTiming(frames=300, seconds=171.0)}

    gsap, three = build_measurements(scenes, timings, fps=30, manifest_weights={"gsap": 1, "three": 6})

    assert (gsap.video_seconds, gsap.capture_seconds, gsap.seconds_per_video_second) == (10.0, 30.0, 3.0)
    assert (gsap.ms_per_frame, gsap.measured_weight, gsap.manifest_weight) == (100.0, 1, 1)
    assert three.libraries == ("gsap", "three")
    assert (three.seconds_per_video_second, three.ms_per_frame) == (17.1, 570.0)
    assert (three.measured_weight, three.manifest_weight) == (6, 6)


def measured_pair() -> tuple[BenchmarkScene, BenchmarkScene, dict[str, CaptureTiming]]:
    timings = {"gsap": CaptureTiming(frames=60, seconds=7.05), "canvas2d": CaptureTiming(frames=60, seconds=14.8)}
    return scene("gsap"), scene("canvas2d"), timings


def test_the_table_is_markdown_with_aligned_columns() -> None:
    gsap, canvas, timings = measured_pair()
    measurements = build_measurements([gsap, canvas], timings, fps=30, manifest_weights={"gsap": 1, "canvas2d": 2})

    lines = format_table(measurements).splitlines()

    assert len(lines) == 4
    assert len({len(line) for line in lines}) == 1
    assert [cell.strip() for cell in lines[0].strip("|").split("|")] == [
        "Library",
        "Scene libraries",
        "Scene",
        "Frames",
        "Capture s",
        "s per video s",
        "ms per frame",
        "Measured weight",
        "Manifest weight",
    ]
    assert set(lines[1].replace("|", "").replace(" ", "")) == {"-"}
    assert [cell.strip() for cell in lines[3].strip("|").split("|")] == [
        "canvas2d",
        "gsap, canvas2d, noise",
        "library-pattern",
        "60",
        "14.80",
        "7.400",
        "246.7",
        "2",
        "2",
    ]


def test_the_summary_and_json_say_that_only_capture_is_measured() -> None:
    gsap, canvas, timings = measured_pair()
    measurements = build_measurements([gsap, canvas], timings, fps=30, manifest_weights={"gsap": 1, "canvas2d": 2})
    arguments = parse_arguments(["--libraries", "gsap", "canvas2d", "--seconds", "2"])

    summary = format_summary(arguments, cpus=8)
    report = json.loads(report_json(arguments, 8, measurements))

    assert CAPTURE_NOTE in summary
    assert "16:9 1080p, 2 s scene, 30 fps, 1 capture page(s)" in summary
    assert report["measures"] == CAPTURE_NOTE
    assert (report["aspect"], report["seconds"], report["pages"], report["baseline"]) == ("16:9", 2.0, 1, "gsap")
    assert [item["library"] for item in report["results"]] == ["gsap", "canvas2d"]
    assert report["results"][1]["measured_weight"] == 2


def test_the_defaults_measure_every_library_for_ten_seconds_on_one_page() -> None:
    arguments = parse_arguments([])

    assert arguments.libraries == list(LIBRARIES)
    assert (arguments.seconds, arguments.fps, arguments.pages, arguments.runs) == (10.0, 30, 1, 1)
    assert (arguments.ffmpeg, arguments.ffprobe, arguments.json) == ("ffmpeg", "ffprobe", False)


@pytest.mark.parametrize("argv", [["--seconds", "0.5"], ["--seconds", "121"], ["--runs", "0"], ["--libraries", "vue"]])
def test_invalid_arguments_are_refused(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        parse_arguments(argv)


async def test_the_sink_counts_frames_and_keeps_nothing() -> None:
    sink = DiscardingSink()

    await sink.write(b"png")
    await sink.write(b"png")

    assert sink.frames == 2
    assert await sink.finish() is None
