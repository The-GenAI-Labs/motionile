import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import pytest
import pytest_asyncio
from playwright.async_api import Browser, async_playwright
from playwright.async_api import Error as PlaywrightError

from motionile.engine.media.frames import frame_index
from motionile.engine.render.runtime import RuntimeVersion, load_runtime_bundle

pytestmark = [pytest.mark.slow, pytest.mark.asyncio(loop_scope="module")]

PARITY_FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "media" / "frame-index-parity.json"
EVALUATE_CASES = """(cases) => cases.map((item) =>
  window.Motionile.frameIndex(item.tMs, item.startMs, item.fps, item.frameCount, item.loop))"""


def parity_cases() -> list[dict[str, Any]]:
    document = cast("dict[str, Any]", json.loads(PARITY_FIXTURE.read_text(encoding="utf-8")))
    return cast("list[dict[str, Any]]", document["cases"])


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def browser() -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        try:
            launched = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
        except PlaywrightError as error:
            pytest.skip(f"Chromium is not available: {error.message.splitlines()[0]}")
        yield launched
        await launched.close()


async def runtime_indexes(browser: Browser, cases: list[dict[str, Any]]) -> list[int]:
    script = load_runtime_bundle(RuntimeVersion.V1_1).asset("motionile.js")
    assert script is not None
    page = await browser.new_page()
    try:
        await page.add_script_tag(content=script.body.decode("utf-8"))
        return cast("list[int]", await page.evaluate(EVALUATE_CASES, cases))
    finally:
        await page.close()


async def test_the_runtime_frame_index_matches_every_case_of_the_shared_fixture(browser: Browser) -> None:
    cases = parity_cases()

    indexes = await runtime_indexes(browser, cases)

    assert len(cases) >= 100
    mismatches = [(case, found) for case, found in zip(cases, indexes, strict=True) if found != case["expected"]]
    assert mismatches == []


async def test_the_fixture_still_matches_the_python_implementation() -> None:
    for case in parity_cases():
        found = frame_index(case["tMs"], case["startMs"], case["fps"], case["frameCount"], loop=case["loop"])
        assert found == case["expected"], case


async def test_seeking_inside_a_frame_boundary_lands_on_the_next_frame(browser: Browser) -> None:
    boundaries = [
        {"tMs": index * 1000 / fps, "startMs": 0, "fps": fps, "frameCount": 1000, "loop": False}
        for fps in (24, 25, 30, 60)
        for index in range(1, 200)
    ]

    indexes = await runtime_indexes(browser, boundaries)

    expected = [index for _ in (24, 25, 30, 60) for index in range(1, 200)]
    assert indexes == expected
