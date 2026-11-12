import pytest
from pydantic import JsonValue

from motionile.engine.ai.prompts import (
    load_prompt_sources,
    load_runtime_one_two_reference,
    load_runtime_reference,
    new_canary,
    render_prompt,
    runtime_reference_for,
)
from motionile.engine.ai.prompts.loader import (
    RUNTIME_ONE_TWO_HEADING,
    PromptSourceError,
    runtime_reference_parts,
    split_runtime_reference,
)
from motionile.engine.ai.prompts.runtime_tables import (
    COMPONENTS_PLACEHOLDER,
    LIBRARIES_PLACEHOLDER,
    RuntimeTablesError,
    component_list,
    example_text,
    library_table,
    props_text,
    render_runtime_tables,
    type_label,
)
from motionile.engine.ai.scenes.models import StaticFindingCode
from motionile.engine.render.library_rules import load_library_rules
from motionile.engine.render.models import IssueCode
from motionile.engine.render.runtime.components import EMPTY_CATALOG, ComponentSpec, load_component_catalog

FORBIDDEN_PHRASES = ("guarantee", "promise", "100% accurate", "perfect", "flawless", "never fail", "todo")
RUNTIME_ONE_TWO_CODES = (
    IssueCode.NONDETERMINISTIC_LOOP,
    IssueCode.SCENE_TOO_HEAVY,
    IssueCode.SHADER_TIMEOUT,
    IssueCode.WEBGL_UNAVAILABLE,
    IssueCode.LIBRARY_UNKNOWN,
    IssueCode.LIBRARY_INTEGRITY,
    IssueCode.LIBRARY_UNDECLARED,
    IssueCode.CANVAS_BLANK,
    IssueCode.CANVAS_STATIC,
    IssueCode.CANVAS_CONTRAST_LOW,
)
SOURCES = {source.key: source for source in load_prompt_sources()}


def spec(
    schema: dict[str, JsonValue], composed: tuple[str, ...] = (), examples: tuple[dict[str, JsonValue], ...] = ()
) -> ComponentSpec:
    return ComponentSpec(
        name="sample",
        group="data",
        script="components/data.js",
        description="A sample component.",
        render_cost_weight=1,
        schema=schema,
        composed_props=composed,
        examples=examples,
    )


def test_the_base_reference_stops_before_the_runtime_one_two_section() -> None:
    base = load_runtime_reference()

    assert RUNTIME_ONE_TWO_HEADING not in base
    assert runtime_reference_for(runtime_one_two=False) == base
    assert base.endswith("\n")


def test_the_runtime_one_two_reference_is_the_base_plus_the_rendered_section() -> None:
    reference = load_runtime_one_two_reference()

    assert reference.startswith(load_runtime_reference().rstrip("\n"))
    assert runtime_reference_for(runtime_one_two=True) == reference
    assert reference.count(RUNTIME_ONE_TWO_HEADING) == 1
    assert LIBRARIES_PLACEHOLDER not in reference
    assert COMPONENTS_PLACEHOLDER not in reference


def test_the_runtime_one_two_reference_lists_every_library_component_and_code() -> None:
    reference = load_runtime_one_two_reference()
    rules = load_library_rules()

    for name in rules.names():
        assert f"| `{name}` |" in reference
    for name in load_component_catalog().names():
        assert f"- `{name}` (" in reference
    for code in StaticFindingCode:
        assert f"`{code.value}`" in reference
    for issue in RUNTIME_ONE_TWO_CODES:
        assert f"`{issue.value}`" in reference
    for helper in ("ctx.three", "ctx.pixi", "ctx.canvas", "ctx.lottie", "ctx.anime", "ctx.katex", "ctx.rough"):
        assert f"`{helper}(" in reference
    for budget in ("maxLibrariesPerScene", "maxComponentsPerScene", "sceneWeightBudget", "runtimeAssets"):
        assert f"`{budget}`" in reference


def test_the_runtime_one_two_reference_is_plain_ascii_without_promises() -> None:
    reference = load_runtime_one_two_reference()
    written = reference.replace(library_table(load_library_rules()), "")

    assert reference.isascii()
    assert "\t" not in reference
    assert written != reference
    for phrase in FORBIDDEN_PHRASES:
        assert phrase not in written.lower()


@pytest.mark.parametrize("key", ["scene.module", "repair.scene"])
def test_the_scene_prompts_render_with_the_runtime_one_two_reference(key: str) -> None:
    source = SOURCES[key]

    text = render_prompt(source.body, {"runtime_reference": load_runtime_one_two_reference()}, new_canary())

    assert load_runtime_one_two_reference() in text
    assert "`SceneModuleV2`" in text
    assert "`scene-module@2`" in text
    assert "runtimeVersion: 1.2" in text
    assert source.version == 3


def test_the_planner_states_the_library_hint_rule() -> None:
    planner = SOURCES["planner.storyboard"]

    assert planner.version == 3
    assert "a rotating 3D laptop shows the dashboard" in planner.body
    assert "flat composition" in planner.body


def test_a_reference_without_its_section_is_refused() -> None:
    with pytest.raises(PromptSourceError):
        split_runtime_reference("## runtime@1 reference\n\nBody\n")


def test_the_section_holds_each_placeholder_exactly_once() -> None:
    _, section = runtime_reference_parts()

    assert section.split("\n").count(LIBRARIES_PLACEHOLDER) == 1
    assert section.split("\n").count(COMPONENTS_PLACEHOLDER) == 1
    with pytest.raises(RuntimeTablesError):
        render_runtime_tables("no placeholders", load_library_rules(), EMPTY_CATALOG)


def test_the_library_table_follows_the_load_order_and_marks_gsap_as_always_loaded() -> None:
    rules = load_library_rules()
    table = library_table(rules).split("\n")

    rows = [line.split(" | ")[0].strip("| `") for line in table[2:]]
    assert rows == [rule.name for rule in rules.ordered(rules.names())]
    assert "always loaded" in table[2]
    assert "`setAnimationLoop`" in next(line for line in table if line.startswith("| `three`"))


def test_an_empty_catalog_points_the_model_at_the_library_helpers() -> None:
    assert "No components are available" in component_list(EMPTY_CATALOG)


def test_prop_types_are_summarised_with_their_bounds() -> None:
    root: dict[str, JsonValue] = {
        "$defs": {"word": {"type": "object", "properties": {"word": {"type": "integer"}}}},
    }

    assert type_label({"type": "string", "minLength": 1, "maxLength": 80}, root) == "string 1..80"
    assert type_label({"type": "number", "minimum": 0}, root) == "number >= 0"
    assert type_label({"enum": ["a", "b"]}, root) == "one of a|b"
    assert type_label({"$ref": "#/$defs/word"}, root) == "object {word}"
    assert type_label({"type": "array", "items": {"type": "string"}, "maxItems": 4}, root) == "array of string <= 4"
    assert type_label({"anyOf": [{"type": "boolean"}, {"const": 1}]}, root) == "boolean or exactly 1"
    assert type_label({"type": "string", "pattern": "^[a-z0-9-]{1,64}$"}, root) == "string matching `^[a-z0-9-]{1,64}$`"


def test_props_list_required_props_first_and_hide_composer_written_ones() -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["code"],
        "properties": {
            "language": {"type": "string", "maxLength": 20},
            "code": {"type": "string", "maxLength": 8000},
            "highlighted": {"type": "array"},
        },
    }

    assert props_text(spec(schema, ("highlighted",))) == "`code` string <= 8000; `language`? string <= 20"


def test_a_component_line_shows_its_first_short_example_as_compact_json() -> None:
    long_example: dict[str, JsonValue] = {"title": "x" * 600}
    short_example: dict[str, JsonValue] = {"title": "Sales", "max": 10}

    assert example_text(spec({}, examples=(long_example, short_example))) == (
        ' Example props: `{"max":10,"title":"Sales"}`'
    )
    assert example_text(spec({}, examples=({"title": "a `tick`"},))) == ""
    assert example_text(spec({})) == ""
