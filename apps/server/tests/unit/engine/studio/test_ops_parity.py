import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import TypeAdapter

from motionile.engine.studio import (
    AssetFacts,
    StoredOp,
    StudioOpError,
    TimelineDocument,
    apply_batch,
    inverse_ops,
)

FIXTURE = Path(__file__).resolve().parents[5].parent / "tests" / "fixtures" / "studio" / "ops-parity.json"
OPS = TypeAdapter(list[StoredOp])


def load_fixture() -> dict[str, Any]:
    return cast("dict[str, Any]", json.loads(FIXTURE.read_text(encoding="utf-8")))


DOCUMENT = load_fixture()
CASES: list[dict[str, Any]] = DOCUMENT["cases"]
ASSETS = {
    item["id"]: AssetFacts(
        item["id"], item["kind"], item["durationMs"], item["width"], item["height"], item["hasAudio"]
    )
    for item in DOCUMENT["assets"]
}


def test_the_shared_fixture_covers_every_public_operation() -> None:
    names = {op["op"] for case in CASES for op in case["ops"]}

    assert DOCUMENT["schema"] == "studio-ops-parity@1"
    assert names >= {
        "add_clip",
        "move_clip",
        "trim_clip",
        "split_clip",
        "delete_clips",
        "ripple_delete",
        "set_clip_properties",
        "set_transition",
        "add_track",
        "update_track",
        "delete_track",
        "reorder_tracks",
        "add_captions_from_transcript",
        "set_project",
    }
    assert any("error" in case for case in CASES)


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_server_applies_what_the_web_preview_expects(case: dict[str, Any]) -> None:
    document = TimelineDocument.model_validate(case["document"])
    ops = OPS.validate_python(case["ops"])

    if "error" in case:
        with pytest.raises(StudioOpError) as raised:
            apply_batch(document, ops, ASSETS)
        assert raised.value.code.value == case["error"]["code"]
        assert raised.value.op_index == case["error"]["opIndex"]
    else:
        assert apply_batch(document, ops, ASSETS).model_dump(mode="json") == case["expected"]


@pytest.mark.parametrize("case", [case for case in CASES if "expected" in case], ids=lambda case: case["name"])
def test_every_successful_batch_has_an_exact_inverse(case: dict[str, Any]) -> None:
    before = TimelineDocument.model_validate(case["document"])
    after = apply_batch(before, OPS.validate_python(case["ops"]), ASSETS)

    restored = apply_batch(after, inverse_ops(before, after), ASSETS, validate_each=False)

    assert restored == before
    assert apply_batch(restored, inverse_ops(after, restored), ASSETS, validate_each=False) == after


@pytest.mark.parametrize("case", [case for case in CASES if "error" in case], ids=lambda case: case["name"])
def test_a_refused_batch_leaves_the_document_untouched(case: dict[str, Any]) -> None:
    document = TimelineDocument.model_validate(case["document"])
    snapshot = document.model_dump(mode="json")

    with pytest.raises(StudioOpError):
        apply_batch(document, OPS.validate_python(case["ops"]), ASSETS)

    assert document.model_dump(mode="json") == snapshot
