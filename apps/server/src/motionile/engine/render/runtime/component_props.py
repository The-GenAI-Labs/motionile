import math
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TypeGuard

from pydantic import JsonValue

MAX_PROP_PROBLEMS = 10
MAX_SCHEMA_DEPTH = 32
LOCAL_DEFINITIONS_PREFIX = "#/$defs/"
ANNOTATION_KEYWORDS = frozenset(
    {"$schema", "$id", "$defs", "title", "description", "default", "examples", "deprecated", "readOnly"}
)
VALIDATION_KEYWORDS = frozenset(
    {
        "type",
        "enum",
        "const",
        "properties",
        "required",
        "additionalProperties",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "minLength",
        "maxLength",
        "pattern",
        "items",
        "minItems",
        "maxItems",
        "uniqueItems",
        "anyOf",
        "oneOf",
        "$ref",
    }
)
SUPPORTED_KEYWORDS = ANNOTATION_KEYWORDS | VALIDATION_KEYWORDS
JSON_TYPES = frozenset({"string", "number", "integer", "boolean", "object", "array", "null"})

type Schema = Mapping[str, JsonValue]


class PropsSchemaError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PropProblem:
    path: str
    message: str

    def describe(self) -> str:
        return f"{self.path or 'props'}: {self.message}"


def child_path(path: str, key: str | int) -> str:
    if isinstance(key, int):
        return f"{path}[{key}]"
    return f"{path}.{key}" if path else key


def as_schema(value: JsonValue, where: str) -> Schema:
    if not isinstance(value, dict):
        raise PropsSchemaError(f"{where} must be a schema object")
    return value


def schema_list(value: JsonValue, where: str) -> list[Schema]:
    if not isinstance(value, list) or not value:
        raise PropsSchemaError(f"{where} must be a non-empty list of schemas")
    return [as_schema(item, f"{where}[{index}]") for index, item in enumerate(value)]


def declared_types(schema: Schema) -> tuple[str, ...]:
    raw = schema.get("type")
    if raw is None:
        return ()
    names = [raw] if isinstance(raw, str) else raw
    if not isinstance(names, list) or not names:
        raise PropsSchemaError("type must be a type name or a non-empty list of type names")
    result: list[str] = []
    for name in names:
        if not isinstance(name, str) or name not in JSON_TYPES:
            raise PropsSchemaError(f"type {name!r} is not a JSON type")
        result.append(name)
    return tuple(result)


def nested_schemas(schema: Schema) -> list[Schema]:
    nested: list[Schema] = []
    for keyword in ("anyOf", "oneOf"):
        if keyword in schema:
            nested.extend(schema_list(schema[keyword], keyword))
    properties = schema.get("properties")
    if properties is not None:
        nested.extend(
            as_schema(item, f"properties.{name}") for name, item in as_schema(properties, "properties").items()
        )
    if "items" in schema:
        nested.append(as_schema(schema["items"], "items"))
    additional = schema.get("additionalProperties")
    if additional is not None and not isinstance(additional, bool):
        nested.append(as_schema(additional, "additionalProperties"))
    definitions = schema.get("$defs")
    if definitions is not None:
        nested.extend(as_schema(item, f"$defs.{name}") for name, item in as_schema(definitions, "$defs").items())
    return nested


def check_pattern(schema: Schema) -> None:
    pattern = schema.get("pattern")
    if pattern is None:
        return
    if not isinstance(pattern, str):
        raise PropsSchemaError("pattern must be a string")
    try:
        re.compile(pattern)
    except re.error as error:
        raise PropsSchemaError(f"pattern {pattern!r} is not a valid expression") from error


def check_schema(schema: Schema, root: Schema, depth: int = 0) -> None:
    if depth > MAX_SCHEMA_DEPTH:
        raise PropsSchemaError("the schema nests too deeply")
    unsupported = sorted(set(schema) - SUPPORTED_KEYWORDS)
    if unsupported:
        raise PropsSchemaError(f"unsupported schema keywords: {', '.join(unsupported)}")
    declared_types(schema)
    reference = schema.get("$ref")
    if reference is not None:
        resolve_reference(root, reference)
    check_pattern(schema)
    for item in nested_schemas(schema):
        check_schema(item, root, depth + 1)


def validate_schema(schema: Schema) -> None:
    check_schema(schema, schema)


def resolve_reference(root: Schema, reference: JsonValue) -> Schema:
    if not isinstance(reference, str) or not reference.startswith(LOCAL_DEFINITIONS_PREFIX):
        raise PropsSchemaError(f"only local {LOCAL_DEFINITIONS_PREFIX}<name> references are supported")
    definitions = root.get("$defs")
    name = reference.removeprefix(LOCAL_DEFINITIONS_PREFIX)
    if not isinstance(definitions, dict) or name not in definitions:
        raise PropsSchemaError(f"reference {reference} does not exist")
    return as_schema(definitions[name], reference)


def is_number(value: JsonValue) -> TypeGuard[int | float]:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def is_integer(value: JsonValue) -> bool:
    return is_number(value) and float(value).is_integer()


TYPE_CHECKS: dict[str, Callable[[JsonValue], bool]] = {
    "string": lambda value: isinstance(value, str),
    "integer": is_integer,
    "number": is_number,
    "boolean": lambda value: isinstance(value, bool),
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
    "null": lambda value: value is None,
}


def matches_type(value: JsonValue, name: str) -> bool:
    check = TYPE_CHECKS.get(name)
    return check is not None and check(value)


def type_problems(value: JsonValue, schema: Schema, path: str) -> Iterator[PropProblem]:
    names = declared_types(schema)
    if names and not any(matches_type(value, name) for name in names):
        yield PropProblem(path, f"must be {' or '.join(names)}")


def bound(schema: Schema, keyword: str) -> float | None:
    value = schema.get(keyword)
    return float(value) if is_number(value) else None


def number_problems(value: float, schema: Schema, path: str) -> Iterator[PropProblem]:
    minimum = bound(schema, "minimum")
    maximum = bound(schema, "maximum")
    above = bound(schema, "exclusiveMinimum")
    below = bound(schema, "exclusiveMaximum")
    if minimum is not None and value < minimum:
        yield PropProblem(path, f"must be at least {minimum:g}")
    if maximum is not None and value > maximum:
        yield PropProblem(path, f"must be at most {maximum:g}")
    if above is not None and value <= above:
        yield PropProblem(path, f"must be greater than {above:g}")
    if below is not None and value >= below:
        yield PropProblem(path, f"must be less than {below:g}")


def string_problems(value: str, schema: Schema, path: str) -> Iterator[PropProblem]:
    shortest = bound(schema, "minLength")
    longest = bound(schema, "maxLength")
    if shortest is not None and len(value) < shortest:
        yield PropProblem(path, f"must have at least {shortest:g} characters")
    if longest is not None and len(value) > longest:
        yield PropProblem(path, f"must have at most {longest:g} characters")
    pattern = schema.get("pattern")
    if isinstance(pattern, str) and re.search(pattern, value) is None:
        yield PropProblem(path, "does not match the expected format")


def canonical(value: JsonValue) -> str:
    if isinstance(value, dict):
        return "{" + ",".join(f"{key!r}:{canonical(item)}" for key, item in sorted(value.items())) + "}"
    if isinstance(value, list):
        return "[" + ",".join(canonical(item) for item in value) + "]"
    return f"{type(value).__name__}:{value!r}"


def array_problems(value: list[JsonValue], schema: Schema, root: Schema, path: str) -> Iterator[PropProblem]:
    fewest = bound(schema, "minItems")
    most = bound(schema, "maxItems")
    if fewest is not None and len(value) < fewest:
        yield PropProblem(path, f"must have at least {fewest:g} items")
    if most is not None and len(value) > most:
        yield PropProblem(path, f"must have at most {most:g} items")
        return
    if schema.get("uniqueItems") is True and len({canonical(item) for item in value}) != len(value):
        yield PropProblem(path, "must not repeat items")
    items = schema.get("items")
    if isinstance(items, dict):
        for index, item in enumerate(value):
            yield from value_problems(item, items, root, child_path(path, index))


def object_problems(value: dict[str, JsonValue], schema: Schema, root: Schema, path: str) -> Iterator[PropProblem]:
    raw_properties = schema.get("properties")
    properties: Schema = raw_properties if isinstance(raw_properties, dict) else {}
    required = schema.get("required")
    if isinstance(required, list):
        for name in required:
            if isinstance(name, str) and name not in value:
                yield PropProblem(child_path(path, name), "is required")
    additional = schema.get("additionalProperties", True)
    for name, item in value.items():
        declared = properties.get(name)
        if isinstance(declared, dict):
            yield from value_problems(item, declared, root, child_path(path, name))
        elif additional is False:
            yield PropProblem(child_path(path, name), "is not a known property")
        elif isinstance(additional, dict):
            yield from value_problems(item, additional, root, child_path(path, name))


def choice_problems(value: JsonValue, schema: Schema, root: Schema, path: str) -> Iterator[PropProblem]:
    any_of = schema.get("anyOf")
    if isinstance(any_of, list):
        options = [as_schema(item, "anyOf") for item in any_of]
        if not any(not first_problems(value, option, root, path) for option in options):
            yield PropProblem(path, "does not match any allowed form")
    one_of = schema.get("oneOf")
    if isinstance(one_of, list):
        options = [as_schema(item, "oneOf") for item in one_of]
        matched = sum(1 for option in options if not first_problems(value, option, root, path))
        if matched != 1:
            yield PropProblem(path, "must match exactly one allowed form")


def first_problems(value: JsonValue, schema: Schema, root: Schema, path: str) -> list[PropProblem]:
    problems: list[PropProblem] = []
    for problem in value_problems(value, schema, root, path):
        problems.append(problem)
        break
    return problems


def value_problems(value: JsonValue, schema: Schema, root: Schema, path: str) -> Iterator[PropProblem]:
    reference = schema.get("$ref")
    if reference is not None:
        yield from value_problems(value, resolve_reference(root, reference), root, path)
    type_errors = list(type_problems(value, schema, path))
    if type_errors:
        yield from type_errors
        return
    enum = schema.get("enum")
    if isinstance(enum, list) and canonical(value) not in {canonical(item) for item in enum}:
        yield PropProblem(path, "is not one of the allowed values")
    if "const" in schema and canonical(value) != canonical(schema["const"]):
        yield PropProblem(path, "is not the allowed value")
    yield from choice_problems(value, schema, root, path)
    if isinstance(value, bool):
        return
    if isinstance(value, int | float):
        yield from number_problems(float(value), schema, path)
    elif isinstance(value, str):
        yield from string_problems(value, schema, path)
    elif isinstance(value, list):
        yield from array_problems(value, schema, root, path)
    elif isinstance(value, dict):
        yield from object_problems(value, schema, root, path)


def prop_problems(value: JsonValue, schema: Schema, *, limit: int = MAX_PROP_PROBLEMS) -> list[PropProblem]:
    problems: list[PropProblem] = []
    for problem in value_problems(value, schema, schema, ""):
        problems.append(problem)
        if len(problems) >= limit:
            break
    return problems


def describe_problems(problems: Sequence[PropProblem]) -> str:
    return "; ".join(problem.describe() for problem in problems)
