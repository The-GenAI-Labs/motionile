import json
from pathlib import Path
from typing import Any, cast

import pytest

from motionile.modules.publishing import CountingMethod
from motionile.modules.publishing.counting import count_text, find_urls

FIXTURE = Path(__file__).resolve().parents[5].parent / "tests" / "fixtures" / "publishing" / "counting-parity.json"


def load_cases() -> list[dict[str, Any]]:
    document = cast("dict[str, list[dict[str, Any]]]", json.loads(FIXTURE.read_text(encoding="utf-8")))
    return document["cases"]


CASES = load_cases()


@pytest.mark.unit
def test_the_shared_fixture_is_present() -> None:
    assert len(CASES) > 90


@pytest.mark.unit
@pytest.mark.parametrize("case", CASES, ids=[repr(case["text"][:40]) for case in CASES])
def test_the_server_counts_what_the_web_composer_expects(case: dict[str, Any]) -> None:
    text = case["text"]

    assert count_text(CountingMethod.CHARACTERS, text) == case["characters"]
    assert count_text(CountingMethod.UTF16, text) == case["utf16"]
    assert count_text(CountingMethod.GRAPHEMES, text) == case["graphemes"]
    assert count_text(CountingMethod.BYTES, text) == case["bytes"]
    assert count_text(CountingMethod.X_WEIGHTED, text) == case["x_weighted"]
    assert [text[start:end] for start, end in find_urls(text)] == case["urls"]
