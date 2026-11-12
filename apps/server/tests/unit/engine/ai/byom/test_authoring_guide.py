import json

from tests.unit.engine.ai.support import active_prompt_from

from motionile.engine.ai.byom import (
    RUNTIME_VERSION,
    authoring_guide,
    guide_text,
    library_selection_text,
    runtime_contract,
    runtime_one_two_contract,
    scene_module_schema,
    scene_module_v2_schema,
    storyboard_schema,
)
from motionile.engine.ai.prompts import load_prompt_sources
from motionile.engine.ai.prompts.canary import CANARY_PREFIX, OutputScanner, shingles_of, words_of
from motionile.engine.ai.prompts.loader import load_runtime_reference, runtime_reference_parts
from motionile.engine.ai.scenes.models import SceneModule, SceneModuleV2
from motionile.engine.ai.skills import load_library, shipped_system_skills
from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.render.library_rules import load_library_rules
from motionile.engine.render.runtime.components import load_component_catalog

SHARED_WORDS = 12


def published_texts() -> list[str]:
    guide = authoring_guide()
    return [
        guide.guide,
        guide.runtime_contract,
        json.dumps(guide.storyboard_schema),
        json.dumps(guide.scene_module_schema),
        guide.runtime_one_two_contract,
        json.dumps(guide.scene_module_v2_schema),
        json.dumps(guide.library_registry),
        json.dumps(guide.component_catalog),
        guide.library_selection,
    ]


def shared_runs(text: str, protected: str) -> set[tuple[str, ...]]:
    protected_shingles = set(shingles_of(words_of(protected), SHARED_WORDS))
    return {shingle for shingle in shingles_of(words_of(text), SHARED_WORDS) if shingle in protected_shingles}


def test_the_guide_carries_the_runtime_version_and_both_documents() -> None:
    guide = authoring_guide()

    assert guide.runtime_version == RUNTIME_VERSION == "runtime@1"
    assert guide.guide == guide_text()
    assert guide.runtime_contract == runtime_contract()
    assert "storyboard@2" in guide.guide
    assert "scene-module@1" in guide.guide


def test_the_schemas_are_generated_from_the_real_models() -> None:
    assert storyboard_schema()["$id"] == "motionile://schemas/storyboard@2"
    assert scene_module_schema()["$id"] == "motionile://schemas/scene-module@1"
    stored = {key: value for key, value in storyboard_schema().items() if key not in {"$id", "$schema"}}
    assert stored == Storyboard.model_json_schema(by_alias=True, mode="validation")
    module_properties = scene_module_schema()["properties"]
    assert isinstance(module_properties, dict)
    assert {"sceneId", "builder", "css", "assets"} <= set(module_properties)
    assert set(SceneModule.model_json_schema(by_alias=True)["properties"]) == set(module_properties)


def test_no_published_text_contains_a_prompt_canary() -> None:
    prompts = [active_prompt_from(source) for source in load_prompt_sources()]
    scanner = OutputScanner(prompts, ())

    for text in published_texts():
        assert CANARY_PREFIX not in text
        assert not scanner.contains_canary(text)
        assert all(prompt.canary not in text for prompt in prompts)


def test_no_published_text_repeats_a_system_prompt() -> None:
    sources = load_prompt_sources()
    scanner = OutputScanner([active_prompt_from(source) for source in sources], ())

    for text in published_texts():
        assert not scanner.overlaps_prompts(text)
        for source in sources:
            assert shared_runs(text, source.body) == set(), source.key


def test_no_published_text_repeats_the_scene_prompt_runtime_reference() -> None:
    reference = load_runtime_reference()
    _, section = runtime_reference_parts()

    for text in published_texts():
        assert shared_runs(text, reference) == set()
        assert shared_runs(text, section) == set()


def test_no_published_text_repeats_a_system_skill() -> None:
    skills = load_library()

    assert skills
    for text in published_texts():
        for skill in skills:
            assert shared_runs(text, skill.body) == set(), skill.slug
        for system_skill in shipped_system_skills():
            assert shared_runs(text, system_skill.body) == set(), system_skill.slug


def test_the_guide_carries_the_runtime_one_two_documents() -> None:
    guide = authoring_guide()

    assert guide.runtime_one_two_contract == runtime_one_two_contract()
    assert guide.library_selection == library_selection_text()
    assert "scene-module@2" in guide.guide
    assert "runtime@1.2" in guide.runtime_one_two_contract
    v2_properties = scene_module_v2_schema()["properties"]
    assert scene_module_v2_schema()["$id"] == "motionile://schemas/scene-module@2"
    assert isinstance(v2_properties, dict)
    assert set(SceneModuleV2.model_json_schema(by_alias=True)["properties"]) == set(v2_properties)


def test_the_library_registry_lists_public_fields_of_every_library_in_load_order() -> None:
    registry = authoring_guide().library_registry
    rules = load_library_rules()
    entries = registry["libraries"]

    assert registry["runtime"] == "runtime@1.2"
    assert isinstance(entries, list)
    assert [entry["name"] for entry in entries if isinstance(entry, dict)] == [
        rule.name for rule in rules.ordered(rules.names())
    ]
    for entry in entries:
        assert isinstance(entry, dict)
        assert set(entry) == {
            "name",
            "version",
            "license",
            "licenseUrl",
            "exposedGlobals",
            "adapter",
            "capabilities",
            "renderCostWeight",
            "bannedApis",
        }


def test_the_component_catalog_publishes_schemas_without_composer_written_props() -> None:
    catalog = load_component_catalog()
    published = authoring_guide().component_catalog["components"]

    assert isinstance(published, list)
    assert [entry["name"] for entry in published if isinstance(entry, dict)] == list(catalog.names())
    for entry in published:
        assert isinstance(entry, dict)
        spec = catalog.get(str(entry["name"]))
        assert spec is not None
        schema = entry["propsSchema"]
        assert isinstance(schema, dict)
        properties = schema.get("properties", {})
        assert isinstance(properties, dict)
        assert not set(spec.composed_props) & set(properties)
        assert entry["renderCostWeight"] == spec.render_cost_weight
