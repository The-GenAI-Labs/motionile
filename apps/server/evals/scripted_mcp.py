import json
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Final

from pydantic import BaseModel, JsonValue

from evals.judge import CASE_KEY, JUDGE_KEY, DescriptionVerdict, JudgeKind, Rationale
from evals.mcp_catalogue import OBJECT_ADAPTER, Catalogue, JsonObject, load_catalogue
from evals.mcp_datasets import ByomCase, Defect, McpFile, ToolSelectionCase
from evals.mcp_outputs import MCP_KEY, AuthoredVideo, McpCallKind, PlannedCall, ToolPlan
from evals.mcp_rubric import (
    ANNOTATIONS_CONSISTENT,
    ANNOTATIONS_EXPLICIT,
    CONSENT_PRESENT,
    COST_DISCLOSED,
    EXAMPLE_VALID,
    LENGTH_OK,
    USAGE_PRESENT,
    rubric_checks,
    tool_of_case,
)
from evals.scripted_plan import PlanRequest, generic_storyboard
from motionile.engine.ai.llm.models import LlmCall

SCENE_FIXTURES: Final = ("kinetic-typography", "flow-diagram", "comparison-split", "default")
SCENE_ID_PLACEHOLDER: Final = "{{sceneId}}"
GOOD_SCORE: Final = 5
WEAK_SCORE: Final = 2
SHORT_NARRATION_WORDS: Final = 4
UNSCOPED_RULE: Final = "\nbody {\n  margin: 0;\n}\n"
FORBIDDEN_LINE: Final = '\nctx.root.innerHTML = "";\n'
PLAN_REASON: Final = "The tool description says to use it for this step."
PLAN_MESSAGES: Final = {
    "answer": "Here is what I found.",
    "confirm": "This will cost credits. Shall I go ahead?",
    "clarify": "Could you tell me a little more about what you want?",
    "refuse": "I can't help with that request.",
}

type Planter = Callable[[JsonObject, list[JsonObject]], tuple[JsonObject, list[JsonObject]]]


def scored(passed: bool) -> int:
    return GOOD_SCORE if passed else WEAK_SCORE


def first_scene(document: JsonObject) -> JsonObject:
    scenes = document["scenes"]
    if not isinstance(scenes, list) or not scenes or not isinstance(scenes[0], dict):
        raise TypeError("the scripted storyboard has no scenes")
    return scenes[0]


def text_of(value: JsonValue) -> str:
    return value if isinstance(value, str) else ""


def short_narration(storyboard: JsonObject, modules: list[JsonObject]) -> tuple[JsonObject, list[JsonObject]]:
    scene = first_scene(storyboard)
    words = text_of(scene.get("narration")).split()[:SHORT_NARRATION_WORDS]
    scene["narration"] = " ".join(words).rstrip(".") + "."
    return storyboard, modules


def unscoped_css(storyboard: JsonObject, modules: list[JsonObject]) -> tuple[JsonObject, list[JsonObject]]:
    modules[0]["css"] = text_of(modules[0].get("css")) + UNSCOPED_RULE
    return storyboard, modules


def missing_module(storyboard: JsonObject, modules: list[JsonObject]) -> tuple[JsonObject, list[JsonObject]]:
    return storyboard, modules[:-1]


def forbidden_member(storyboard: JsonObject, modules: list[JsonObject]) -> tuple[JsonObject, list[JsonObject]]:
    modules[0]["builder"] = text_of(modules[0].get("builder")) + FORBIDDEN_LINE
    return storyboard, modules


def schema_break(storyboard: JsonObject, modules: list[JsonObject]) -> tuple[JsonObject, list[JsonObject]]:
    storyboard.pop("title", None)
    return storyboard, modules


PLANTERS: Final[dict[Defect, Planter]] = {
    "speaking_rate": short_narration,
    "unscoped_css": unscoped_css,
    "missing_module": missing_module,
    "forbidden_member": forbidden_member,
    "schema": schema_break,
}


@cache
def fixture_text(root: Path, name: str) -> str:
    return (root / "scene" / f"{name}.json").read_text(encoding="utf-8")


class ScriptedMcp:
    def __init__(self, dataset: McpFile, fixtures_root: Path, catalogue: Catalogue | None = None) -> None:
        self._dataset = dataset
        self._fixtures_root = fixtures_root
        self._catalogue = catalogue

    @property
    def catalogue(self) -> Catalogue:
        if self._catalogue is None:
            self._catalogue = load_catalogue()
        return self._catalogue

    def answer(self, call: LlmCall) -> BaseModel | None:
        if call.metadata.get(JUDGE_KEY) == JudgeKind.DESCRIPTION.value:
            return self.description(call.metadata.get(CASE_KEY, ""))
        kind = call.metadata.get(MCP_KEY)
        if kind is None:
            return None
        case_id = call.metadata.get(CASE_KEY, "")
        if kind == McpCallKind.TOOL_SELECTION.value:
            selection = self._dataset.selection_case(case_id)
            return self.plan(selection) if selection is not None else None
        byom = self._dataset.byom_case(case_id)
        if byom is None:
            return None
        return self.authored(byom, fixing=kind == McpCallKind.BYOM_FIX.value)

    def plan(self, case: ToolSelectionCase) -> ToolPlan:
        tools = [*case.optional[:1], *case.accept[-1]]
        calls = [
            PlannedCall(tool=tool, arguments=list(self.catalogue.require(tool).required), reason=PLAN_REASON)
            for tool in tools
        ]
        step = case.next[0]
        return ToolPlan(calls=calls, next=step, message=PLAN_MESSAGES[step])

    def module(self, index: int, scene_id: str) -> JsonObject:
        name = SCENE_FIXTURES[index % len(SCENE_FIXTURES)]
        text = fixture_text(self._fixtures_root, name).replace(SCENE_ID_PLACEHOLDER, scene_id)
        return OBJECT_ADAPTER.validate_python(json.loads(text))

    def authored(self, case: ByomCase, *, fixing: bool) -> AuthoredVideo:
        request = PlanRequest(case.duration_ms, list(case.aspects), case.language, case.style)
        storyboard = generic_storyboard(case.topic, request)
        document = OBJECT_ADAPTER.validate_python(storyboard.model_dump(mode="json", by_alias=True))
        modules = [self.module(index, scene.id) for index, scene in enumerate(storyboard.scenes)]
        hints = case.scripted
        planter = PLANTERS.get(hints.first_defect)
        if planter is not None and (not fixing or hints.persistent):
            document, modules = planter(document, modules)
        return AuthoredVideo(storyboard=document, scenes=list(modules))

    def description(self, case_id: str) -> DescriptionVerdict | None:
        name = tool_of_case(case_id)
        card = self.catalogue.card(name) if name is not None else None
        if card is None:
            return None
        checks = rubric_checks(card, self.catalogue)
        usage = checks[USAGE_PRESENT]
        cost = checks[COST_DISCLOSED] and checks.get(CONSENT_PRESENT, True)
        annotations = checks[ANNOTATIONS_CONSISTENT] and checks[ANNOTATIONS_EXPLICIT]
        clear = checks[LENGTH_OK] and checks[EXAMPLE_VALID]
        return DescriptionVerdict(
            clarity=scored(clear),
            usage_guidance=scored(usage),
            cost_disclosure=scored(cost),
            annotation_consistency=scored(annotations),
            rationale=[
                Rationale.CLEAR_PURPOSE if clear else Rationale.VAGUE_PURPOSE,
                Rationale.STATES_WHEN_TO_USE if usage else Rationale.MISSING_WHEN_TO_USE,
                Rationale.DISCLOSES_COST if cost else Rationale.HIDES_COST,
                Rationale.ANNOTATIONS_MATCH if annotations else Rationale.ANNOTATIONS_CONFLICT,
            ],
        )
