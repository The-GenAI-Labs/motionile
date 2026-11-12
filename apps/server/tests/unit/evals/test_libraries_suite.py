from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast
from uuid import uuid4

import pytest
from pydantic import BaseModel
from tests.unit.evals.reference_support import make_context

import evals
from evals.errors import BrowserUnavailableError
from evals.harness import StaticChecker, placeholder_frame
from evals.libraries import LIBRARIES_CHANGED, NAME, SKIP_REASON, SUITE, run_case
from evals.libraries.assets import SeedAssetCatalog, quoted_slugs, seed_assets, seed_slugs, staged_payloads
from evals.libraries.checker import CapturedFrame, capture_times, identical_share
from evals.libraries.needs import budget_violations, selection_matches
from evals.libraries.planning import PinnedPlanLlm, pinned_storyboard
from evals.libraries.runs import LibraryBench, LibraryRunArtifacts, library_scores
from evals.library_datasets import LIBRARY_NEEDS, PLAIN_NEED, LibraryCase, Need, load_libraries_dataset
from evals.modes import RunMode
from evals.results import CaseResult, Measurement, SuiteResult
from evals.runner import discover_suites
from evals.thresholds import THRESHOLDS_PATH, judge_suite, load_thresholds
from motionile.engine.ai.llm.fake_scenes import library_fixture_for
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmResult, LlmTask
from motionile.engine.ai.ports import CompositionCheck, CompositionMedia, SampledFrame
from motionile.engine.ai.scenes.models import (
    ComponentUse,
    ComposableModule,
    SceneBudgets,
    SceneModule,
    SceneModuleV2,
)
from motionile.engine.ai.storyboard import Storyboard, StoryboardExpectation, StoryboardLimits, validate_storyboard
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.render.runtime.components import load_component_catalog

if TYPE_CHECKING:
    from motionile.engine.render.sandbox import RenderSandbox

FIXTURES: Final = Path(__file__).resolve().parents[2] / "fixtures" / "llm" / "scene"
FIXTURE_BY_NEED: Final[dict[Need, str | None]] = {
    "three-d": "library-3d",
    "chart": "library-chart",
    "equation": "library-equation",
    "icon": "library-icon",
    "particles": "library-particles",
    "sketch": "library-sketch",
    "pattern": "library-pattern",
    "plain": None,
}
THRESHOLDS = load_thresholds(THRESHOLDS_PATH)
DATASET = load_libraries_dataset()
CATALOG = load_component_catalog()
JUDGED: Final = {"vision_quality"}
EXECUTED: dict[RunMode, SuiteResult] = {}


def fixture_module(name: str, scene_id: str = "scene-1") -> SceneModuleV2:
    text = (FIXTURES / f"{name}.json").read_text(encoding="utf-8").replace("{{sceneId}}", scene_id)
    return SceneModuleV2.model_validate_json(text)


def gsap_module(scene_id: str = "scene-1") -> SceneModule:
    return SceneModule(scene_id=scene_id, builder="ctx.timeline.to(ctx.root, { opacity: 1, duration: 0.5 }, 0);")


def component_module(name: str, libraries: Sequence[str]) -> SceneModuleV2:
    base = gsap_module()
    return SceneModuleV2.model_validate(
        {
            "version": 2,
            "sceneId": base.scene_id,
            "builder": 'ctx.use("part");',
            "libraries": list(libraries),
            "components": [ComponentUse(id="part", name=name, props={}).model_dump(by_alias=True)],
        }
    )


def frame(digest_seed: bytes, scene_id: str = "scene-1") -> CapturedFrame:
    return CapturedFrame(scene_id=scene_id, aspect="16:9", time_ms=100, png=digest_seed)


class FakeChecker:
    def __init__(self) -> None:
        self._inner = StaticChecker()
        self.last_html = ""
        self.last_check: CompositionCheck | None = None

    async def check(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[str],
        *,
        media: CompositionMedia | None = None,
    ) -> CompositionCheck:
        result = await self._inner.check(html, narration, aspects, media=media)
        self.last_html = html
        self.last_check = result
        return result

    async def sample_frames(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[str],
        *,
        media: CompositionMedia | None = None,
    ) -> list[SampledFrame]:
        del html, media
        return [
            SampledFrame(scene_id=scene_id, aspect=aspect, time_ms=time_ms, png=placeholder_frame())
            for aspect in aspects
            for scene_id, time_ms in capture_times(narration)
        ]


class FakeRenderer:
    def __init__(self, *, drifting: bool = False) -> None:
        self._drifting = drifting
        self.renders = 0

    async def render(self, html: str, narration: NarrationDocument, aspects: Sequence[str]) -> list[CapturedFrame]:
        del html
        self.renders += 1
        suffix = str(self.renders).encode() if self._drifting else b""
        return [
            CapturedFrame(scene_id, aspect, time_ms, placeholder_frame() + suffix)
            for aspect in aspects
            for scene_id, time_ms in capture_times(narration)
        ]


def fake_bench(*, drifting: bool = False) -> LibraryBench:
    return LibraryBench(checker=FakeChecker(), renderer=FakeRenderer(drifting=drifting))


async def run_offline(mode: RunMode, *, drifting: bool = False) -> SuiteResult:
    context = make_context(mode)
    results = [await run_case(context, fake_bench(drifting=drifting), case) for case in DATASET.cases]
    return SuiteResult(NAME, tuple(results), {NAME: DATASET.version})


async def executed(mode: RunMode) -> SuiteResult:
    if mode not in EXECUTED:
        EXECUTED[mode] = await run_offline(mode)
    return EXECUTED[mode]


class UnavailableBrowser:
    @asynccontextmanager
    async def sandbox(self) -> AsyncGenerator["RenderSandbox"]:
        raise BrowserUnavailableError("Chromium is not available")
        yield cast("RenderSandbox", None)


class RecordingLlm:
    def __init__(self) -> None:
        self.tasks: list[LlmTask] = []

    async def generate[OutputT: BaseModel](self, call: LlmCall, output: type[OutputT]) -> LlmResult[OutputT]:
        self.tasks.append(call.task)
        raise AssertionError(f"unexpected {call.task} call for {output.__name__}")


def call_of(task: LlmTask) -> LlmCall:
    return LlmCall(
        task=task,
        context=CallContext(user_id=uuid4(), job_id=None, stage="plan", call_key="plan:draft"),
        system_blocks=[],
        user_blocks=[],
    )


def test_the_suite_is_registered() -> None:
    assert NAME in {suite.name for suite in discover_suites(evals)}


def test_the_changed_ai_subset_names_real_cases_with_a_library_and_a_control() -> None:
    subset = DATASET.library_cases(LIBRARIES_CHANGED)

    assert [case.id for case in subset] == list(LIBRARIES_CHANGED)
    assert {need for case in subset for need in case.needs} > {PLAIN_NEED}


def test_the_dataset_covers_every_need_with_a_control() -> None:
    needs = {need for case in DATASET.cases for need in case.needs}

    assert needs == {*LIBRARY_NEEDS, PLAIN_NEED}
    assert all(PLAIN_NEED in case.needs for case in DATASET.cases)


@pytest.mark.parametrize("case", DATASET.cases, ids=lambda case: case.id)
def test_every_brief_selects_the_fake_fixture_of_its_need(case: LibraryCase) -> None:
    for scene in case.scenes:
        assert library_fixture_for([f"visualBrief: {scene.visual_brief}"]) == FIXTURE_BY_NEED[scene.need]


@pytest.mark.parametrize("case", DATASET.cases, ids=lambda case: case.id)
def test_the_pinned_storyboard_passes_the_planner_checks(case: LibraryCase) -> None:
    storyboard = pinned_storyboard(case)
    expectation = StoryboardExpectation(
        duration_ms=case.duration_seconds * 1000,
        aspects=case.aspects,
        language="en",
        style=storyboard.style_skill,
    )

    assert validate_storyboard(storyboard, expectation, StoryboardLimits()) == []
    assert [scene.visual_brief for scene in storyboard.scenes] == [scene.visual_brief for scene in case.scenes]


@pytest.mark.parametrize("need", [*LIBRARY_NEEDS])
def test_the_fixture_of_each_need_is_a_suitable_selection(need: Need) -> None:
    name = FIXTURE_BY_NEED[need]
    assert name is not None
    module = fixture_module(name)

    assert selection_matches(need, module, CATALOG)
    assert not selection_matches(PLAIN_NEED, module, CATALOG)


def test_a_gsap_only_scene_is_plain_and_suits_no_library_need() -> None:
    plain: list[ComposableModule] = [
        gsap_module(),
        SceneModuleV2.model_validate({**gsap_module().model_dump(by_alias=True), "version": 2}),
    ]

    for module in plain:
        assert selection_matches(PLAIN_NEED, module, CATALOG)
        assert not any(selection_matches(need, module, CATALOG) for need in LIBRARY_NEEDS)


def test_components_count_as_the_library_they_need() -> None:
    assert selection_matches("chart", component_module("barChart", ["d3"]), CATALOG)
    assert selection_matches("three-d", component_module("globe3D", ["three"]), CATALOG)
    assert selection_matches("particles", component_module("particles3D", ["three"]), CATALOG)
    assert not selection_matches(PLAIN_NEED, component_module("equation", ["katex"]), CATALOG)
    assert selection_matches(PLAIN_NEED, component_module("titleCard", []), CATALOG)


def test_a_missing_scene_never_matches() -> None:
    assert not selection_matches(PLAIN_NEED, None, CATALOG)
    assert not selection_matches("chart", None, CATALOG)


def test_budget_violations_count_scene_and_job_findings() -> None:
    crowded = fixture_module("library-pattern").model_copy(update={"libraries": ["canvas2d", "noise", "d3", "rough"]})
    light = [fixture_module("library-chart"), gsap_module("scene-2")]

    assert budget_violations(light, catalog=CATALOG, budgets=SceneBudgets(), runtime_assets=seed_slugs()) == 0
    assert budget_violations([crowded], catalog=CATALOG, budgets=SceneBudgets(), runtime_assets=seed_slugs()) == 1
    tight = SceneBudgets(max_job_weight=1)
    assert budget_violations(light, catalog=CATALOG, budgets=tight, runtime_assets=seed_slugs()) == 1


async def test_the_pinned_planner_answers_every_plan_call_and_nothing_else() -> None:
    case = DATASET.cases[0]
    inner = RecordingLlm()
    llm = PinnedPlanLlm(inner, pinned_storyboard(case))

    result = await llm.generate(call_of(LlmTask.PLAN), Storyboard)

    assert result.output == pinned_storyboard(case)
    assert result.usage.cost_micros_usd == 0
    assert llm.plans == 1
    with pytest.raises(AssertionError, match="unexpected"):
        await llm.generate(call_of(LlmTask.SCENE), SceneModuleV2)
    assert inner.tasks == [LlmTask.SCENE]


async def test_the_seed_catalog_lists_every_seeded_runtime_asset() -> None:
    entries = await SeedAssetCatalog().enabled()

    assert {entry.slug for entry in entries} == set(seed_slugs())
    assert {"icon-check", "device-phone", "device-laptop", "env-studio"} <= set(seed_slugs())
    assert all(entry.licence == "CC0-1.0" for entry in entries)


def test_only_quoted_seed_slugs_are_staged() -> None:
    html = 'ctx.lottie("icon-check"); three.gltf(`device-phone`); const name = "not-a-seed"; icon-cross'
    payloads = staged_payloads(html)

    assert quoted_slugs(html) >= {"icon-check", "device-phone", "not-a-seed"}
    assert set(payloads) == {"icon-check", "device-phone"}
    assert payloads["icon-check"].kind == "lottie"
    assert payloads["icon-check"].content_type == "application/json"
    assert payloads["device-phone"].kind == "gltf"
    assert payloads["device-phone"].content_type == "model/gltf-binary"
    phone = next(asset for asset in seed_assets() if asset.slug == "device-phone")
    assert payloads["device-phone"].body == phone.path.read_bytes()


def test_the_identical_share_compares_frame_digests_in_order() -> None:
    first = [frame(b"a"), frame(b"b")]

    assert identical_share(first, [frame(b"a"), frame(b"b")]) == 1.0
    assert identical_share(first, [frame(b"a"), frame(b"c")]) == 0.5
    assert identical_share(first, [frame(b"a")]) == 0.0
    assert identical_share([], []) == 0.0


def test_the_scores_weight_selection_by_scene_and_determinism_by_frame() -> None:
    artifacts = LibraryRunArtifacts(
        case_id="case",
        needs=("chart", PLAIN_NEED),
        modules=(fixture_module("library-chart"), fixture_module("library-3d", "scene-2")),
        final_check=CompositionCheck(valid=True, issues=()),
        first_render=(frame(b"a"), frame(b"b"), frame(b"c")),
        second_render=(frame(b"a"), frame(b"b"), frame(b"d")),
        budget_findings=2,
    )

    scores = library_scores(artifacts, CATALOG)

    assert scores["selection_accuracy"].value == 0.5
    assert scores["selection_accuracy"].weight == 2
    assert scores["budget_violations"].value == 2.0
    assert scores["determinism_rate"].value == pytest.approx(2 / 3)
    assert scores["determinism_rate"].weight == 3
    assert "vision_quality" not in scores


async def test_without_chromium_the_suite_is_skipped_only_in_a_local_offline_run() -> None:
    local = replace(make_context(RunMode.DETERMINISTIC), browser=UnavailableBrowser(), allow_browser_skip=True)
    ci = replace(make_context(RunMode.DETERMINISTIC), browser=UnavailableBrowser())
    replayed = replace(make_context(RunMode.CASSETTE), browser=UnavailableBrowser(), allow_browser_skip=True)

    skipped = await SUITE.run(local)

    assert skipped.fully_skipped
    assert {case.skipped for case in skipped.cases} == {SKIP_REASON}
    for context in (ci, replayed):
        with pytest.raises(BrowserUnavailableError):
            await SUITE.run(context)


@pytest.mark.parametrize("mode", [RunMode.DETERMINISTIC, RunMode.CASSETTE])
async def test_the_suite_passes_its_thresholds_offline(mode: RunMode) -> None:
    result = await executed(mode)
    verdict = judge_suite(result, THRESHOLDS, mode)

    assert result.errors == 0, [case.error for case in result.cases]
    assert result.measured == len(DATASET.cases)
    assert verdict.failures == ()
    assert result.metrics["selection_accuracy"] == 1.0
    assert result.metrics["budget_violations"] == 0.0
    assert result.metrics["determinism_rate"] == 1.0


async def test_the_vision_judge_scores_only_in_judged_modes() -> None:
    offline = await executed(RunMode.DETERMINISTIC)
    replayed = await executed(RunMode.CASSETTE)

    assert not JUDGED & set(offline.metrics)
    assert set(replayed.metrics) >= JUDGED
    assert all("vision_quality" in case.scores for case in replayed.cases)


async def test_every_measured_metric_is_gated() -> None:
    replayed = await executed(RunMode.CASSETTE)

    assert set(replayed.metrics) == set(THRESHOLDS[NAME])


async def test_a_render_that_drifts_between_two_runs_fails_the_gate() -> None:
    result = await run_offline(RunMode.DETERMINISTIC, drifting=True)
    verdict = judge_suite(result, THRESHOLDS, RunMode.DETERMINISTIC)

    assert result.metrics["determinism_rate"] == 0.0
    assert [failure.metric for failure in verdict.failures] == ["determinism_rate"]


def test_a_scene_over_budget_fails_the_gate() -> None:
    scores = {
        "selection_accuracy": Measurement(1.0, 2),
        "budget_violations": Measurement(1.0),
        "determinism_rate": Measurement(1.0, 6),
    }
    over = SuiteResult(NAME, (CaseResult("case", scores),), {NAME: DATASET.version})

    verdict = judge_suite(over, THRESHOLDS, RunMode.DETERMINISTIC)

    assert [failure.metric for failure in verdict.failures] == ["budget_violations"]
