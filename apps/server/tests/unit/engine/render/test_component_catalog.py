import json
from pathlib import Path

import pytest
from pydantic import JsonValue

from motionile.engine.render.runtime.component_props import (
    PropsSchemaError,
    Schema,
    describe_problems,
    prop_problems,
    validate_schema,
)
from motionile.engine.render.runtime.components import (
    EMPTY_CATALOG,
    ComponentCatalogError,
    load_component_catalog_from,
)

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "components"


def copy_catalog(target: Path, catalog: dict[str, JsonValue], schemas: dict[str, Schema]) -> Path:
    (target / "schemas").mkdir(parents=True)
    (target / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    for name, schema in schemas.items():
        (target / "schemas" / f"{name}.json").write_text(json.dumps(schema), encoding="utf-8")
    return target


def entry(name: str, **extra: JsonValue) -> dict[str, JsonValue]:
    return {
        "name": name,
        "group": "test",
        "script": "components/test.js",
        "schema": f"schemas/{name}.json",
        "description": "A test component",
        "renderCostWeight": 1,
        **extra,
    }


CLOSED: Schema = {"type": "object", "additionalProperties": False, "properties": {"n": {"type": "integer"}}}


def test_the_fixture_catalog_loads_every_component() -> None:
    catalog = load_component_catalog_from(FIXTURE)

    assert catalog.names() == ("barChart", "codeBlock", "endCard", "globe3D", "lottieIcon")
    chart = catalog.get("barChart")
    assert chart is not None
    assert chart.libraries == ("d3",)
    assert catalog.scripts(["globe3D", "barChart", "barChart"]) == ("components/data.js", "components/three-d.js")
    assert catalog.weight(["globe3D", "barChart", "unknown"]) == 3
    assert catalog.get("missing") is None


def test_a_missing_catalog_is_an_empty_catalog(tmp_path: Path) -> None:
    assert load_component_catalog_from(tmp_path) == EMPTY_CATALOG


def test_props_are_checked_against_the_schema() -> None:
    chart = load_component_catalog_from(FIXTURE).get("barChart")
    assert chart is not None

    assert chart.problems({"bars": [{"label": "A", "value": 1}], "reveal": {"text": "fast", "occurrence": 2}}) == []
    problems = chart.problems({"bars": [{"label": "", "value": -1, "extra": True}], "colour": "red"})
    described = describe_problems(problems)
    assert "bars[0].label: must have at least 1 characters" in described
    assert "bars[0].value: must be at least 0" in described
    assert "bars[0].extra: is not a known property" in described
    assert "colour: is not a known property" in described


def test_composed_props_cannot_be_supplied() -> None:
    code = load_component_catalog_from(FIXTURE).get("codeBlock")
    assert code is not None

    assert code.problems({"code": "x = 1", "language": "python"}) == []
    assert [problem.path for problem in code.problems({"code": "x", "language": "python", "highlighted": []})] == [
        "highlighted"
    ]


@pytest.mark.parametrize(
    ("value", "schema", "message"),
    [
        (True, {"type": "integer"}, "must be integer"),
        (1.5, {"type": "integer"}, "must be integer"),
        (float("nan"), {"type": "number"}, "must be number"),
        ("b", {"enum": ["a"]}, "is not one of the allowed values"),
        ("b", {"const": "a"}, "is not the allowed value"),
        (5, {"type": "number", "exclusiveMaximum": 5}, "must be less than 5"),
        (0, {"type": "number", "exclusiveMinimum": 0}, "must be greater than 0"),
        ([1, 1], {"type": "array", "uniqueItems": True}, "must not repeat items"),
        ([1, 2, 3], {"type": "array", "maxItems": 2}, "must have at most 2 items"),
        ([], {"type": "array", "minItems": 1}, "must have at least 1 items"),
        ("abc", {"type": "string", "maxLength": 2}, "must have at most 2 characters"),
        ("A", {"type": "string", "pattern": "^[a-z]+$"}, "does not match the expected format"),
        ({}, {"type": "object", "required": ["a"]}, "is required"),
        (3, {"anyOf": [{"type": "string"}, {"type": "boolean"}]}, "does not match any allowed form"),
        (3, {"oneOf": [{"type": "integer"}, {"type": "number"}]}, "must match exactly one allowed form"),
        ("x", {"type": ["integer", "null"]}, "must be integer or null"),
    ],
)
def test_the_validator_reports_each_keyword(value: JsonValue, schema: Schema, message: str) -> None:
    problems = prop_problems(value, schema)

    assert problems
    assert message in problems[0].message


def test_valid_values_have_no_problems() -> None:
    schema: Schema = {
        "type": "object",
        "additionalProperties": {"type": "integer"},
        "properties": {"name": {"type": ["string", "null"]}},
    }

    assert prop_problems({"name": None, "count": 2}, schema) == []
    assert prop_problems({"count": "two"}, schema)[0].path == "count"


def test_problem_lists_are_capped() -> None:
    schema: Schema = {"type": "array", "items": {"type": "string"}}

    assert len(prop_problems(list(range(50)), schema, limit=3)) == 3


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "object", "if": {"type": "string"}},
        {"type": "nothing"},
        {"$ref": "https://example.com/schema"},
        {"$ref": "#/$defs/missing"},
        {"pattern": "("},
        {"anyOf": []},
        {"properties": {"a": 3}},
    ],
)
def test_unsupported_schemas_are_refused(schema: Schema) -> None:
    with pytest.raises(PropsSchemaError):
        validate_schema(schema)


def test_catalog_schemas_must_be_closed_objects(tmp_path: Path) -> None:
    open_schema: Schema = {"type": "object", "properties": {}}
    root = copy_catalog(tmp_path, {"version": 1, "components": [entry("loose")]}, {"loose": open_schema})

    with pytest.raises(ComponentCatalogError, match="closed object"):
        load_component_catalog_from(root)


def test_catalog_examples_must_match_their_schema(tmp_path: Path) -> None:
    catalog: dict[str, JsonValue] = {"version": 1, "components": [entry("counter", examples=[{"n": "one"}])]}
    root = copy_catalog(tmp_path, catalog, {"counter": CLOSED})

    with pytest.raises(ComponentCatalogError, match="example"):
        load_component_catalog_from(root)


def test_duplicate_and_malformed_catalogs_are_refused(tmp_path: Path) -> None:
    duplicate = copy_catalog(
        tmp_path / "duplicate", {"version": 1, "components": [entry("counter"), entry("counter")]}, {"counter": CLOSED}
    )
    with pytest.raises(ComponentCatalogError, match="twice"):
        load_component_catalog_from(duplicate)

    malformed = copy_catalog(tmp_path / "malformed", {"version": 2, "components": []}, {})
    with pytest.raises(ComponentCatalogError, match="invalid"):
        load_component_catalog_from(malformed)

    unsupported = copy_catalog(
        tmp_path / "unsupported",
        {"version": 1, "components": [entry("counter")]},
        {"counter": {**CLOSED, "not": {}}},
    )
    with pytest.raises(ComponentCatalogError, match="not supported"):
        load_component_catalog_from(unsupported)
