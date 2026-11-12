import json
from pathlib import Path
from typing import Any, cast

import pytest

from motionile.scripts.export_openapi import main, render_openapi


def test_rendering_is_deterministic() -> None:
    assert render_openapi() == render_openapi()


def test_schema_documents_health_routes() -> None:
    schema = json.loads(render_openapi())

    assert set(schema["paths"]) >= {"/health/live", "/health/ready"}
    assert schema["info"]["title"] == "Motionile API"


REFERENCE_PREFIX = "#/components/schemas/"


@pytest.fixture(scope="module")
def openapi_schema() -> dict[str, Any]:
    return json.loads(render_openapi())


def schema_references(node: object) -> set[str]:
    if isinstance(node, dict):
        mapping = cast(dict[str, object], node)
        found = {value for key, value in mapping.items() if key == "$ref" and isinstance(value, str)}
        return found.union(*(schema_references(value) for value in mapping.values()))
    if isinstance(node, list):
        return set[str]().union(*(schema_references(item) for item in cast(list[object], node)))
    return set()


def test_every_reference_resolves_to_a_component(openapi_schema: dict[str, Any]) -> None:
    components = set(openapi_schema["components"]["schemas"])

    references = schema_references(openapi_schema)

    assert references
    assert all(reference.startswith(REFERENCE_PREFIX) for reference in references)
    assert {reference.removeprefix(REFERENCE_PREFIX) for reference in references} - components == set()


def test_music_upload_license_url_references_the_media_https_url(openapi_schema: dict[str, Any]) -> None:
    schemas = openapi_schema["components"]["schemas"]

    license_url = schemas["Body_admin_music_upload_music_track"]["properties"]["licenseUrl"]

    assert license_url == {"$ref": f"{REFERENCE_PREFIX}HttpsUrl"}
    assert schemas["HttpsUrl"]["minLength"] == 9
    assert schemas["BrandHttpsUrl"]["pattern"] == r"^https://\S+$"


def test_output_has_sorted_keys_and_trailing_newline(tmp_path: Path) -> None:
    output = tmp_path / "openapi.json"

    main(["--output", str(output)])

    content = output.read_text(encoding="utf-8")
    assert content.endswith("}\n")
    assert content == json.dumps(json.loads(content), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
